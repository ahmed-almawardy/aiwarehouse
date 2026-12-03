import json
from pathlib import Path
from uuid import UUID, uuid4
from langgraph.graph import StateGraph, START, END
from langgraph.runtime import Runtime
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.agents.state import AgentContext, AgentState
from app.ai.factory import get_chat_model
from app.core.config import settings
from app.core.permissions import can_manage_stock, can_write_products
from app.db.session import AsyncSessionLocal
from app.models.entities import Product, ProductProp, ProductImage, ProductMerchantStock
from app.services.barcodes import decode_barcodes
from app.services.catalog import (
    create_draft_product,
    get_product_by_barcode,
    serialize_product,
    update_product_price_quantity,
)
from app.services.inventory import create_product_prop_batch, product_prop_dict
from app.services.openai_images import (
    describe_product_image_async,
    generate_three_variants_async,
    verify_product_candidates_async,
)
from app.services.storage import public_media_url
from app.services.vector_search import search_image
from app.services.image_match_scoring import filter_image_matches
from app.services.database_agent import run_database_assistant
from app.services.product_command import parse_product_command
from app.services.stock_sale import run_sale
from app.services.product_command_rules import format_catalog_update_message, select_product_color
from app.services.product_activity_reports import (
    parse_activity_report_request,
    generate_product_activity_report,
)

def _message_content(message) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts).strip()
    return str(content).strip()


def _format_product_text(result: dict) -> str:
    # Catalog mutation outcomes take precedence over the visual-match summary.
    # Otherwise an image_match result can hide a successful product update.
    update_message = format_catalog_update_message(result)
    if update_message:
        return update_message

    result_type = result.get("type")
    if result_type == "barcode_match":
        product = result.get("product") or {}
        return (
            f"تم العثور على المنتج المطابق للباركود {result.get('barcode')}: "
            f"{product.get('name', 'منتج بدون اسم')} "
            f"(رمز المنتج: {product.get('sku') or 'غير محدد'})."
        )
    if result_type == "barcode_scan":
        return "تمت قراءة الباركود والعثور على المنتج في الكتالوج."
    if result_type == "image_match":
        if result.get("relation") == "same_product":
            return "تم العثور على صورة المنتج الأصلية في الكتالوج، وأكد الفحص البصري أنها للمنتج نفسه."
        if result.get("relation") == "score_threshold_match":
            return (
                f"تم العثور على صورة محفوظة في الكتالوج تجاوزت حد المطابقة البصري "
                f"({result.get('score_percent', 0)}% مقابل حد {result.get('match_threshold_percent', 88)}%). "
                "أعرض الصورة الأصلية المسجلة للمنتج."
            )
        return "تم العثور على منتجات متشابهة بصرياً. هذه اقتراحات وليست إثباتاً لهوية المنتج أو باركوده."
    if result_type == "product_creation_pending":
        missing = result.get("missing_fields") or ["price", "quantity"]
        labels = {"price": "السعر", "quantity": "الكمية", "color_name": "اسم لون المنتج", "color_hex": "رمز اللون HEX"}
        requested = " و".join(labels.get(field, field) for field in missing)
        base = (
            "لم أجد صورة مطابقة بدرجة لا تقل عن حد المطابقة المطلوب. أنشأت وصف المنتج وثلاث صور جديدة. "
            f"قبل حفظ المنتج، أرسل {requested} من فضلك. لم يتم إنشاء سجل المنتج بعد."
        )
        detail = str(result.get("message") or "").strip()
        return f"{base} {detail}" if detail and detail not in base else base
    if result_type == "product_prop_created":
        batch = result.get("product_prop") or {}
        product = result.get("product") or {}
        return (
            f"تمت إضافة دفعة جديدة للمنتج {product.get('name', '')}: "
            f"السعر {batch.get('price')} {batch.get('currency')}، "
            f"الكمية {batch.get('quantity')}، اللون {batch.get('color_name')}. "
            "تم الاحتفاظ بالباركود والمنتج الأصلي دون إنشاء منتج مكرر."
        )
    if result_type == "product_batch_pending":
        missing = result.get("missing_fields") or []
        labels = {"price": "السعر", "quantity": "الكمية", "color_name": "اسم اللون", "color_hex": "رمز اللون HEX"}
        requested = " و".join(labels.get(field, field) for field in missing)
        return f"تم التعرف على المنتج الموجود. لإضافة دفعة جديدة، أرسل {requested}. لم يتم تغيير أي مخزون حتى الآن."
    if result_type == "product_created":
        return "تم إنشاء المنتج كمسودة بعد استلام السعر والكمية، مع الوصف والصور الثلاث والباركود."
    if result_type == "creation_cancelled":
        return "تم إلغاء إنشاء المنتج، ولم تتم إضافة أي سجل إلى الكتالوج."
    if result_type == "generated":
        if result.get("catalog_saved"):
            return "لم أجد منتجاً مطابقاً. أضفت المنتج كمسودة بعد استلام السعر والكمية."
        return "لم أجد منتجاً مطابقاً، لذلك أنشأت ثلاث صور للمعاينة. لم يتم حفظ منتج جديد في الكتالوج."
    if result_type == "not_found":
        return result.get("message", "لم أتمكن من العثور على المنتج.")
    if result.get("catalog_update", {}).get("status") == "updated":
        return "تم تحديث بيانات المنتج بنجاح."
    return "تمت معالجة طلبك."


def _has_product_values(command: dict) -> bool:
    return any(command.get(field) is not None for field in ("price", "price_delta", "quantity", "quantity_delta"))


async def extract_product_command(state: AgentState):
    """Parse explicit product commands; pending drafts use the current turn only."""
    if state.get("mode") == "database":
        return {"product_command": {"action": "none"}}
    message = state.get("message", "")
    if state.get("pending_product") and state.get("mode") == "image" and not state.get("image_path"):
        # The prefix makes this a create-value extraction task, but the parser
        # is instructed to extract values only from this turn.
        command = await parse_product_command(
            "Create this pending product using only these values: " + message
        )
        return {"product_command": command}
    command = await parse_product_command(message)
    if state.get("mode") == "image" and command.get("action") not in {"update", "sell"}:
        # An unmatched image is already an explicit create workflow. Accept
        # explicit price/quantity values even if the user did not say "create".
        command = await parse_product_command(
            "Create a product from the uploaded image using only these values: " + message
        )
    return {"product_command": command}


def _build_product_approval_draft(
    *, description: dict, source_image: Path, generated: list[dict],
    price, quantity: int, color_name: str, color_hex: str, currency: str,
) -> dict:
    return {
        "product_name": str(description.get("subject") or "New product")[:255],
        "description": str(description.get("description") or "Generated from an uploaded product image"),
        "description_data": description,
        "source_image_path": str(source_image.resolve()),
        "generated_images": [
            {"variant": str(item["variant"]), "path": str(Path(item["path"]).resolve())}
            for item in generated
        ],
        "price": str(price),
        "quantity": int(quantity),
        "color_name": color_name,
        "color_hex": color_hex,
        "currency": str(currency or settings.product_currency).upper(),
    }


async def complete_pending_product(state: AgentState, runtime: Runtime[AgentContext]):
    """Complete a staged AI draft only after price, quantity, color and stock destination are known."""
    pending = state.get("pending_product") or {}
    message = (state.get("message") or "").strip()
    normalized = message.casefold()
    if normalized in {"cancel", "cancel creation", "never mind", "nevermind", "stop", "إلغاء", "الغاء", "إلغاء الإنشاء", "الغاء الانشاء"}:
        return {
            "pending_product": None,
            "result": {"type": "creation_cancelled", "catalog_saved": False},
        }

    command = state.get("product_command") or {}
    if command.get("currency_error"):
        # Keep any separately valid quantity, but never accept a price expressed
        # in a currency different from the catalog's configured currency.
        incoming_quantity = command.get("quantity")
        pending = {
            **pending,
            "quantity": incoming_quantity if incoming_quantity is not None else pending.get("quantity"),
            "price": pending.get("price"),
        }
        return {
            "pending_product": pending,
            "result": {
                "type": "product_creation_pending",
                "description": pending.get("description") or {},
                "images": pending.get("images") or [],
                "missing_fields": ["price"] + ([] if pending.get("quantity") is not None else ["quantity"]),
                "message": command["currency_error"],
            }
        }
    if command.get("parse_error"):
        return {
            "result": {
                "type": "product_creation_pending",
                "description": pending.get("description") or {},
                "images": pending.get("images") or [],
                "missing_fields": [field for field in ("price", "quantity") if pending.get(field) is None],
                "message": "I could not parse the values. Please provide price and quantity clearly.",
            }
        }

    price = command.get("price") if command.get("price") is not None else pending.get("price")
    quantity = command.get("quantity") if command.get("quantity") is not None else pending.get("quantity")

    # Preserve a user-selected color across clarification turns. Older pending
    # records did not store color_source, so infer it by comparing the staged
    # color with the vision description before deciding its precedence.
    pending_description = pending.get("description") or {}
    pending_color_name = pending.get("color_name")
    pending_color_hex = pending.get("color_hex")
    pending_vision_name = pending_description.get("primary_color_name")
    pending_vision_hex = pending_description.get("primary_color_hex")
    pending_color_source = pending.get("color_source")
    if pending_color_source is None and pending_color_name:
        same_as_vision = (
            str(pending_color_name).strip().casefold() == str(pending_vision_name or "").strip().casefold()
            and str(pending_color_hex or "").strip().upper() == str(pending_vision_hex or "").strip().upper()
        )
        pending_color_source = "vision" if same_as_vision else "user"

    pending_user_name = pending_color_name if pending_color_source == "user" else None
    pending_user_hex = pending_color_hex if pending_color_source == "user" else None
    pending_detected_name = pending_color_name if pending_color_source != "user" else None
    pending_detected_hex = pending_color_hex if pending_color_source != "user" else None
    try:
        pending_confidence = float(pending.get("color_confidence", pending_description.get("primary_color_confidence", 0.0)))
    except (TypeError, ValueError):
        pending_confidence = 0.0

    color_name, color_hex, color_source = select_product_color(
        explicit_color_name=command.get("color_name") or pending_user_name,
        explicit_color_hex=command.get("color_hex") or pending_user_hex,
        detected_color_name=pending_detected_name,
        detected_color_hex=pending_detected_hex,
        detected_color_confidence=pending_confidence,
    )
    missing = [field for field, value in (("price", price), ("quantity", quantity), ("color_name", color_name), ("color_hex", color_hex)) if value is None]
    if missing:
        pending = {**pending, "price": price, "quantity": quantity, "color_name": color_name or pending_user_name or pending_detected_name, "color_hex": color_hex, "color_source": color_source if color_name else pending_color_source}
        return {
            "pending_product": pending,
            "result": {
                "type": "product_creation_pending",
                "description": pending.get("description") or {},
                "images": pending.get("images") or [],
                "missing_fields": missing,
                "message": "Before saving, provide the product price, quantity and color. The receiving merchant is selected later, only when you stock the product.",
            }
        }

    if int(quantity) > 0 and runtime.context.user_role != "moderator" and not can_manage_stock(runtime.context.user_role):
        pending = {**pending, "price": price, "quantity": quantity, "color_name": color_name, "color_hex": color_hex, "color_source": color_source}
        return {
            "pending_product": pending,
            "result": {
                "type": "product_creation_pending",
                "description": pending.get("description") or {},
                "images": pending.get("images") or [],
                "missing_fields": [],
                "catalog_saved": False,
                "message": "Only Admin/Dev accounts can set a positive initial quantity. Merchant allocation is a separate stock action. No product was created.",
            },
        }

    source_image = Path(str(pending.get("source_image_path") or ""))
    generated = pending.get("generated") or []
    description = pending.get("description") or {}
    if not source_image.is_file() or len(generated) != 3:
        # Do not create a partial product if the staged source assets disappeared.
        return {
            "pending_product": None,
            "result": {
                "type": "not_found",
                "catalog_saved": False,
                "message": "The staged product images are no longer available. Please upload the product photo again.",
            },
        }

    if runtime.context.user_role == "moderator":
        approval_draft = _build_product_approval_draft(
            description=description, source_image=source_image, generated=generated,
            price=price, quantity=int(quantity), color_name=color_name, color_hex=color_hex,
            currency=command.get("currency") or settings.product_currency.upper(),
        )
        return {
            "pending_product": None,
            "approval_draft": approval_draft,
            "generated_images": generated,
            "result": {
                "type": "product_approval_ready",
                "description": description,
                "images": pending.get("images") or [],
                "catalog_saved": False,
                "message": "Your product draft is ready and will be sent to a superadmin for approval. It will not be added to the catalog until approved.",
            },
        }

    async with AsyncSessionLocal() as db:
        product = await create_draft_product(
            db,
            name=str(description.get("subject") or "New product")[:255],
            description=str(description.get("description") or "Generated from an uploaded product image")[:8000],
            source_image=source_image,
            generated=generated,
            actor_role=runtime.context.user_role,
            price=price,
            quantity=quantity,
            color_name=color_name,
            color_hex=color_hex,
            currency=command.get("currency") or settings.product_currency.upper(),
            actor_user_id=runtime.context.user_id,
        )
    serialized = serialize_product(product)
    return {
        "pending_product": None,
        "result": {
            "type": "product_created",
            "description": description,
            "product": serialized,
            "images": pending.get("images") or [],
            "catalog_saved": True,
            "approval_status": "draft",
        },
    }


async def no_match_for_update(state: AgentState):
    if (state.get("product_command") or {}).get("action") == "sell":
        return {
            "result": {
                "type": "not_found",
                "catalog_update": {"status": "not_applied"},
                "message": "لم أتمكن من التحقق من هوية المنتج المراد بيعه. لم يتم بيع أي شيء أو تغيير أي مخزون. جرّب البحث باستخدام الباركود أو رمز SKU.",
            }
        }
    return {
        "result": {
            "type": "not_found",
            "catalog_update": {"status": "not_applied"},
            "message": (
                "لم أتمكن من التحقق من هوية منتج موجود لتحديثه. "
                "لم يتم تغيير السعر أو الكمية، ولم أُنشئ منتجاً جديداً. "
                "جرّب البحث باستخدام الباركود أو رمز SKU."
            ),
        }
    }


async def apply_sale(state: AgentState, runtime: Runtime[AgentContext], command: dict, result: dict):
    """Sell units of the matched product to a merchant (batch rules live in ``stock_sale``)."""
    product_id = state.get("matched_product_id")
    if not product_id:
        return await no_match_for_update(state)
    outcome = await run_sale(
        product_id, command, role=runtime.context.user_role, actor_user_id=runtime.context.user_id,
    )
    product = outcome.pop("product", None)
    result["catalog_update"] = {"action": "sell", **outcome}
    result["message"] = outcome["message"]
    if product is not None:  # the refreshed product replaces the stale match in the chat result
        if result.get("type") == "barcode_match":
            result["product"] = product
        else:
            result["products"] = [product]
    return {"result": result, "product_update_result": result["catalog_update"]}


async def apply_product_command(state: AgentState, runtime: Runtime[AgentContext]):
    """Apply price/quantity changes only to an exact barcode or verified same product."""
    command = state.get("product_command") or {}
    result = dict(state.get("result") or {})
    action = command.get("action")

    if command.get("currency_error"):
        result["catalog_update"] = {
            "status": "rejected", "reason": "unsupported_currency",
            "message": command["currency_error"],
        }
        result["message"] = command["currency_error"]
        return {"result": result}

    if command.get("needs_clarification"):
        result["catalog_update"] = {
            "status": "needs_clarification",
            "message": command.get("clarification_message") or "يرجى تحديد القيمة الدقيقة المطلوبة. لم يتم تغيير المنتج.",
        }
        return {"result": result}

    if command.get("parse_error"):
        result["catalog_update"] = {"status": "not_applied", "reason": "could_not_parse_request"}
        result["message"] = "لم أتمكن من فهم السعر أو الكمية بدقة. لم يتم إجراء أي تغيير؛ أعد كتابة القيم المطلوبة بوضوح."
        return {"result": result}

    if action == "sell":
        return await apply_sale(state, runtime, command, result)

    if action not in {"create", "update"}:
        return {"result": result}

    # Re-uploading a known product photo with a fresh price and quantity is a
    # receipt/batch event. It creates a ProductProp under the existing Product
    # and preserves the barcode. This applies even if the parser classified the
    # natural-language verb as "update".
    is_photo_receipt = (
        state.get("mode") == "image"
        and bool(state.get("image_path"))
        and command.get("price") is not None
        and command.get("quantity") is not None
    )
    create_batch = bool(command.get("create_new_batch")) or action == "create" or is_photo_receipt

    product_id = state.get("matched_product_id")
    if not product_id:
        return await no_match_for_update(state)

    # An uploaded photo that matches an existing catalog product plus explicit
    # price/quantity means a NEW ProductProp receipt batch, not a duplicate
    # Product and not an overwrite of a previous batch.
    if create_batch:
        role = runtime.context.user_role
        if not can_write_products(role):
            result["catalog_update"] = {"status": "permission_denied", "reason": "role"}
            result["message"] = "حسابك لا يملك صلاحية إضافة دفعة للمنتج."
            return {"result": result}
        missing = [field for field in ("price", "quantity") if command.get(field) is None]
        photo_color = state.get("photo_attributes") or {}
        color_name, color_hex, _color_source = select_product_color(
            explicit_color_name=command.get("color_name"),
            explicit_color_hex=command.get("color_hex"),
            detected_color_name=photo_color.get("color_name"),
            detected_color_hex=photo_color.get("color_hex"),
            detected_color_confidence=photo_color.get("confidence", 0.0),
        )
        if not color_name:
            missing.append("color_name")
        if color_name and not color_hex:
            missing.append("color_hex")
        quantity_value = command.get("quantity")
        if quantity_value is not None and int(quantity_value) > 0 and not can_manage_stock(role):
            result["catalog_update"] = {"status": "permission_denied", "reason": "stock_role"}
            result["message"] = "إضافة دفعة بكمية موجبة متاحة لحسابات Admin وDev فقط. لم يتم حفظ أي تغيير."
            return {"result": result}
        if missing:
            result.update({
                "type": "product_batch_pending",
                "missing_fields": list(dict.fromkeys(missing)),
                "message": "تم التعرف على المنتج الموجود. أرسل سعر الدفعة والكمية؛ لن يتم طلب التاجر إلا عند تنفيذ أمر stock لاحقاً. لون الصورة سيُستخدم تلقائياً إذا أمكن التعرف عليه بثقة.",
            })
            return {"result": result}
        if command.get("currency_error"):
            result["message"] = command["currency_error"]
            result["catalog_update"] = {"status": "rejected", "reason": "currency"}
            return {"result": result}
        product = None
        try:
            async with AsyncSessionLocal() as db:
                product = await db.scalar(
                    select(Product).where(Product.id == UUID(str(product_id))).with_for_update()
                    .options(selectinload(Product.product_props))
                )
                if product is None:
                    return await no_match_for_update(state)
                prop = await create_product_prop_batch(
                    db, product,
                    price=command["price"], quantity=int(quantity_value),
                    color_name=color_name, color_hex=color_hex,
                    currency=command.get("currency") or settings.product_currency.upper(),
                    actor_user_id=runtime.context.user_id,
                    note="New receipt batch identified from a repeated product photo in chat.",
                    movement_type="image_identified_new_batch",
                )
                await db.commit()
                await db.refresh(prop)
                product = await db.scalar(
                    select(Product).where(Product.id == UUID(str(product_id))).options(
                        selectinload(Product.barcodes), selectinload(Product.images),
                        selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
                    )
                )
        except ValueError as exc:
            result["catalog_update"] = {"status": "rejected", "reason": "invalid_batch", "message": str(exc)}
            result["message"] = f"لم تتم إضافة الدفعة: {exc}"
            return {"result": result}
        serialized = serialize_product(product) if product else None
        batch = next((item for item in (serialized or {}).get("product_props", []) if item["id"] == str(prop.id)), None)
        return {
            "result": {
                "type": "product_prop_created",
                "relation": "existing_product_new_batch",
                "product": serialized,
                "product_prop": batch,
                "catalog_update": {"status": "batch_created", "product_prop_id": str(prop.id)},
                "message": "تمت إضافة دفعة جديدة للمنتج الموجود مع الاحتفاظ بالباركود نفسه.",
            }
        }

    if not _has_product_values(command):
        result["catalog_update"] = {
            "status": "needs_clarification",
            "message": "تم العثور على المنتج، لكن لم تحدد قيمة جديدة للسعر أو الكمية. لم يتم إجراء أي تغيير.",
        }
        return {"result": result}

    role = runtime.context.user_role
    if not can_write_products(role):
        result["catalog_update"] = {"status": "permission_denied", "updated_fields": []}
        result["message"] = "تم العثور على المنتج، لكن حسابك لا يملك صلاحية تعديل بيانات المنتج."
        return {"result": result}
    if (command.get("quantity") is not None or command.get("quantity_delta") is not None) and not can_manage_stock(role):
        result["catalog_update"] = {"status": "permission_denied", "updated_fields": []}
        result["message"] = "يمكن للمشرف تعديل بيانات المنتج، لكن استلام المخزون وتعديله متاحان لحسابات Admin وDev فقط. لم يتم تغيير المخزون."
        return {"result": result}

    current_product = result.get("product")
    if not isinstance(current_product, dict):
        current_products = result.get("products") or []
        current_product = current_products[0] if current_products and isinstance(current_products[0], dict) else {}
    quantity_before = current_product.get("quantity")
    price_before = current_product.get("price")

    try:
        async with AsyncSessionLocal() as db:
            product = await update_product_price_quantity(
                db,
                product_id,
                actor_role=role,
                price=command.get("price"),
                price_delta=command.get("price_delta"),
                quantity=command.get("quantity"),
                quantity_delta=command.get("quantity_delta"),
                merchant_id=command.get("merchant_identifier"),
                product_prop_id=command.get("product_prop_id"),
                color_name=command.get("color_name"),
                color_hex=command.get("color_hex"),
                currency=command.get("currency") if command.get("currency_explicit") else None,
                actor_user_id=runtime.context.user_id,
            )
    except ValueError as exc:
        result["catalog_update"] = {
            "status": "rejected",
            "reason": "invalid_update",
            "message": f"لم يتم تحديث المنتج: {exc}",
        }
        return {"result": result}

    if product is None:
        return await no_match_for_update(state)

    stock_requested = command.get("quantity") is not None or command.get("quantity_delta") is not None
    stock_attribute_selector = stock_requested and not command.get("product_prop_id") and any(
        command.get(field) is not None for field in ("price", "color_name", "color_hex", "currency")
    )
    updated_fields = [
        field for field in ("price", "quantity")
        if (
            (field == "price" and not stock_attribute_selector and (command.get("price") is not None or command.get("price_delta") is not None))
            or (field == "quantity" and (command.get("quantity") is not None or command.get("quantity_delta") is not None))
        )
    ]
    serialized = serialize_product(product)
    stock_result = getattr(product, "_catalog_stock_result", None) or {}
    raw_movements = stock_result.get("items") or ([stock_result] if stock_result.get("product_prop_id") else [])
    serialized_batches = {row.get("id"): row for row in serialized.get("product_props", [])}
    stock_movements = []
    for movement in raw_movements:
        batch = serialized_batches.get(movement.get("product_prop_id"), {})
        stock_movements.append({
            "product_prop_id": movement.get("product_prop_id"),
            "merchant_id": movement.get("merchant_id"),
            "merchant_name": movement.get("merchant_name"),
            "quantity_delta": movement.get("quantity_delta"),
            "merchant_quantity_before": movement.get("quantity_before"),
            "merchant_quantity_after": movement.get("quantity_after"),
            "batch_quantity": movement.get("batch_quantity", batch.get("quantity")),
            "price": movement.get("price", batch.get("price")),
            "currency": movement.get("currency", batch.get("currency")),
            "color_name": movement.get("color_name", batch.get("color_name")),
            "color_hex": movement.get("color_hex", batch.get("color_hex")),
        })
    result["catalog_update"] = {
        "status": "updated",
        "action": action,
        "updated_fields": updated_fields,
        "quantity_before": quantity_before,
        "quantity_after": serialized.get("quantity"),
        "quantity_delta": command.get("quantity_delta"),
        "price_before": price_before,
        "price_delta": command.get("price_delta"),
        "price_after": serialized.get("price") if (not stock_attribute_selector and (command.get("price") is not None or command.get("price_delta") is not None)) else None,
        "batch_selection": "attributes" if stock_attribute_selector else "product_prop_id" if command.get("product_prop_id") else "fifo" if stock_requested else None,
        "stock_movements": stock_movements,
    }
    if result.get("type") == "barcode_match":
        result["product"] = serialized
    else:
        result["products"] = [serialized]
    result["message"] = "المنتج موجود بالفعل؛ تم تحديث بياناته بدلاً من إنشاء نسخة مكررة." if action == "create" else "تم تحديث بيانات المنتج بنجاح."
    return {
        "matched_product_id": product_id,
        "product_update_result": result["catalog_update"],
        "result": result,
    }


async def load_memory(state: AgentState, runtime: Runtime[AgentContext]):
    if not runtime.context.memory_enabled:
        return {"memory_context": []}
    namespace = ("users", runtime.context.user_id, "memories")
    items = await runtime.store.asearch(namespace, limit=25)
    values = [str(item.value.get("content", "")).strip() for item in items]
    return {"memory_context": [value for value in values if value]}


async def route_start(state: AgentState) -> dict:
    return {}


async def barcode_lookup(state: AgentState):
    barcode = (state.get("barcode") or state.get("decoded_barcode") or "").strip()
    if not barcode:
        return {"result": {"type": "not_found", "message": "No barcode value was supplied or decoded."}}
    async with AsyncSessionLocal() as db:
        product = await get_product_by_barcode(db, barcode)
        if not product:
            return {"result": {"type": "not_found", "barcode": barcode, "message": f"No product is registered with barcode {barcode}."}}
        return {
            "matched_product_id": str(product.id),
            "result": {
                "type": "barcode_match",
                "match_type": "exact_identifier",
                "barcode": barcode,
                "product": serialize_product(product),
            },
        }


async def decode_barcode_image(state: AgentState):
    image_path = Path(state["image_path"])
    try:
        decoded = await __import__("asyncio").to_thread(decode_barcodes, image_path)
    except Exception as exc:
        return {"result": {"type": "not_found", "message": f"Could not decode a barcode from this photo: {exc}"}}
    if not decoded:
        return {"result": {"type": "not_found", "message": "I couldn't read a barcode in this photo. Try a sharper, well-lit image with the full barcode visible."}}
    # Use the first decoded barcode. Multiple codes are returned for a future multi-result UI.
    return {"decoded_barcode": decoded[0]["value"], "decoded_format": decoded[0]["format"]}


async def visual_search(state: AgentState):
    candidates = await __import__("asyncio").to_thread(search_image, state["image_path"], 50)
    # Defense in depth: do not pass below-threshold candidates to the LLM.
    accepted = filter_image_matches(candidates, settings.image_match_threshold)
    return {"candidates": accepted[:settings.max_candidates]}


async def verify_candidates(state: AgentState):
    """Return the best catalog photo only when the combined score clears threshold.

    The numeric DINOv2 + DISK/LightGlue score is the configured acceptance
    gate. Vision-model verification is retained as a separate explanatory
    signal; it cannot silently lower the threshold or suppress a score-qualified
    result. The returned product serialization always exposes the original
    source photo separately from generated variants.
    """
    raw_candidates = sorted(
        filter_image_matches(state.get("candidates", []), settings.image_match_threshold),
        key=lambda item: float(item.get("score", 0.0)),
        reverse=True,
    )
    if not raw_candidates:
        return {"candidates": [], "verification": {"relation": "no_match", "confidence": 0.0}}

    products_for_vision: list[dict] = []
    product_records: dict[str, Product] = {}
    async with AsyncSessionLocal() as db:
        for candidate in raw_candidates[:settings.max_candidates]:
            product_id = str(candidate.get("product_id") or "")
            try:
                parsed_id = UUID(product_id)
            except (ValueError, TypeError):
                continue
            product = await db.scalar(
                select(Product)
                .where(Product.id == parsed_id)
                .options(
                    selectinload(Product.images),
                    selectinload(Product.barcodes),
                    selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
                )
            )
            if not product:
                continue
            # A generated variant is not a substitute for the catalog's source
            # photo. Do not accept this candidate if the original asset is absent.
            product_view = serialize_product(product)
            if not product_view.get("original_image"):
                continue
            image_path_value = candidate.get("image_path")
            if not image_path_value and candidate.get("image_id"):
                try:
                    image_record = await db.get(ProductImage, UUID(str(candidate["image_id"])))
                except ValueError:
                    image_record = None
                image_path_value = image_record.image_path if image_record else None
            if not image_path_value or not Path(image_path_value).is_file():
                continue
            product_records[product_id] = product
            products_for_vision.append({
                "product_id": product_id,
                "image_path": str(Path(image_path_value)),
                "score": float(candidate["score"]),
                "dino_score": candidate.get("dino_score"),
                "geometric_inliers": candidate.get("geometric_inliers", 0),
                "inlier_ratio": candidate.get("inlier_ratio", 0.0),
                "local_match_score": candidate.get("local_match_score", 0.0),
                "same_product_visual_evidence": candidate.get("same_product_visual_evidence", False),
            })

        if not products_for_vision:
            return {"verification": {"relation": "no_match", "confidence": 0.0}}

        verification = {"relation": "unavailable", "confidence": 0.0, "explanation": "Numeric visual score passed; vision verification was unavailable."}
        try:
            verification = await verify_product_candidates_async(
                Path(state["image_path"]), products_for_vision
            )
        except Exception as exc:
            # A secondary VLM outage should not discard a result that already
            # passed the required deterministic visual score threshold.
            verification = {
                "relation": "unavailable",
                "confidence": 0.0,
                "explanation": f"Secondary image verification unavailable ({type(exc).__name__}).",
            }

        # Default to the strongest numeric candidate. The VLM may select another
        # candidate only when it explicitly corroborates same-product identity.
        chosen = products_for_vision[0]
        if (
            verification.get("relation") == "same_product"
            and float(verification.get("confidence", 0.0)) >= 0.80
        ):
            corroborated_id = str(verification.get("candidate_product_id") or "")
            corroborated = next(
                (item for item in products_for_vision if item["product_id"] == corroborated_id),
                None,
            )
            if corroborated is not None:
                chosen = corroborated

        chosen_id = chosen["product_id"]
        visual_score = float(chosen["score"])
        if visual_score < settings.image_match_threshold:
            # Defense in depth, even though candidates were filtered above.
            return {"verification": verification, "candidates": []}

        product = product_records[chosen_id]
        corroborated_same_product = (
            verification.get("relation") == "same_product"
            and str(verification.get("candidate_product_id") or "") == chosen_id
            and float(verification.get("confidence", 0.0)) >= 0.80
        )
        result = {
            "type": "image_match",
            "relation": "same_product" if corroborated_same_product else "score_threshold_match",
            "verification_relation": verification.get("relation"),
            "verification_confidence": float(verification.get("confidence", 0.0) or 0.0),
            "score_percent": round(visual_score * 100.0, 2),
            "match_threshold_percent": round(settings.image_match_threshold * 100.0, 2),
            "reason": verification.get("explanation", ""),
            "products": [serialize_product(product, visual_score)],
        }
        return {
            "verification": verification,
            "matched_product_id": chosen_id,
            "result": result,
        }


async def database_assistant(state: AgentState, runtime: Runtime[AgentContext]):
    """Route audit-report requests to the deterministic reporting service."""
    message = state.get("message", "")
    try:
        is_report_request, period = parse_activity_report_request(message)
    except ValueError as exc:
        result = {"type": "report_request_clarification", "message": str(exc)}
        return {"result": result, "assistant_text": str(exc)}

    if is_report_request:
        if runtime.context.user_role not in {"admin", "dev"}:
            answer = "إنشاء تقارير سجل تغييرات المنتجات متاح لحسابات Admin وDev فقط."
            result = {"type": "report_permission_denied", "message": answer}
            return {"result": result, "assistant_text": answer}
        if period is None:
            answer = (
                "ما الفترة التي تريد تقريرها؟ اكتب اليوم أو هذا الأسبوع أو هذا الشهر أو هذا العام، "
                "أو أرسل تاريخاً محدداً بصيغة YYYY-MM-DD."
            )
            result = {"type": "report_request_clarification", "message": answer}
            return {"result": result, "assistant_text": answer}

        async with AsyncSessionLocal() as report_db:
            report_result = await generate_product_activity_report(
                report_db,
                owner_user_id=UUID(runtime.context.user_id),
                period=period,
            )
        answer = (
            f"تم إنشاء تقرير نشاط المنتجات للفترة {report_result['period_label']}. "
            f"عدد أحداث التغيير المسجلة: {report_result['event_count']}. "
            "أرفقت ملفات PDF وExcel والرسم البياني."
        )
        return {"result": report_result, "assistant_text": answer}

    response = await run_database_assistant(
        state.get("message", ""),
        user_role=runtime.context.user_role,
        actor_user_id=runtime.context.user_id,
        chat_context=state.get("chat_context", []),
    )
    result = {
        "type": "database_answer",
        "answer": response["answer"],
        "role": response["role"],
        "available_tables": response["available_tables"],
        "capabilities": response["capabilities"],
    }
    return {"result": result, "assistant_text": response["answer"]}


async def describe_image(state: AgentState):
    description = await describe_product_image_async(Path(state["image_path"]))
    return {"description": description}


async def detect_product_attributes(state: AgentState):
    """Analyze the uploaded photo to detect the product's own dominant color."""
    image_path = state.get("image_path")
    if not image_path or not Path(image_path).is_file():
        return {"photo_attributes": {"color_name": None, "color_hex": None, "confidence": 0.0}}
    description = await describe_product_image_async(Path(image_path))
    color_name = str(description.get("primary_color_name") or "").strip()
    color_hex = str(description.get("primary_color_hex") or "").strip().upper()
    try:
        confidence = float(description.get("primary_color_confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    import re
    if (
        not color_name
        or color_name.casefold() in {"unknown", "غير معروف", "uncertain"}
        or not re.fullmatch(r"#[0-9A-F]{6}", color_hex)
        or confidence < 0.65
    ):
        return {"photo_attributes": {"color_name": None, "color_hex": None, "confidence": confidence}}
    return {"photo_attributes": {"color_name": color_name[:80], "color_hex": color_hex, "confidence": confidence}}


async def generate_images(state: AgentState, runtime: Runtime[AgentContext]):
    description = state.get("description") or {}
    subject = str(description.get("subject") or "").strip()
    product_description = str(description.get("description") or "").strip()
    if not subject or not product_description:
        return {
            "result": {
                "type": "not_found",
                "catalog_saved": False,
                "message": "تعذر إنشاء وصف موثوق للمنتج من الصورة؛ لم يتم حفظ منتج جديد. أعد المحاولة بصورة أوضح.",
            }
        }

    variants = await generate_three_variants_async(
        Path(state["image_path"]), description
    )
    variant_names = [str(item.get("variant") or "").strip() for item in variants]
    if len(variants) != 3 or len(set(variant_names)) != 3 or any(not name for name in variant_names):
        raise RuntimeError("The image generation provider must return exactly three distinctly named variants.")
    if any(not Path(str(item.get("path") or "")).is_file() for item in variants):
        raise RuntimeError("The image generation provider returned a missing image file.")

    image_results = [
        {"variant": item["variant"], "url": public_media_url(Path(item["path"]))}
        for item in variants
    ]

    command = state.get("product_command") or {}

    # An explicit update must never fall back to creating a new product.
    if command.get("action") == "update":
        return {
            "generated_images": variants,
            "result": {
                "type": "generated",
                "description": description,
                "images": image_results,
                "catalog_saved": False,
                "message": "لم أجد المنتج المطلوب لتحديثه. أنشأت الصور للمعاينة فقط، ولم أضف منتجاً أو أغيّر بيانات المخزون.",
            },
        }

    # Normal users may generate previews, but cannot create catalog records.
    # Authorized writers stage the generated product first and must explicitly
    # provide BOTH price and quantity before a database row is created.
    if can_write_products(runtime.context.user_role):
        valid_explicit_values = not command.get("currency_error") and not command.get("parse_error")
        detected_color_name = str(description.get("primary_color_name") or "").strip()
        try:
            detected_color_confidence = float(description.get("primary_color_confidence", 0.0))
        except (TypeError, ValueError):
            detected_color_confidence = 0.0
        detected_color_hex = str(description.get("primary_color_hex") or "").strip().upper()
        color_name, color_hex, color_source = select_product_color(
            explicit_color_name=command.get("color_name"),
            explicit_color_hex=command.get("color_hex"),
            detected_color_name=detected_color_name,
            detected_color_hex=detected_color_hex,
            detected_color_confidence=detected_color_confidence,
        )
        requested_initial_quantity = int(command.get("quantity") or 0)
        stock_permission_blocked = (
            requested_initial_quantity > 0
            and runtime.context.user_role != "moderator"
            and not can_manage_stock(runtime.context.user_role)
        )
        required_values_ready = (command.get("price") is not None and command.get("quantity") is not None and color_name and color_hex)
        if valid_explicit_values and command.get("action") == "create" and required_values_ready and not stock_permission_blocked:
            if runtime.context.user_role == "moderator":
                approval_draft = _build_product_approval_draft(
                    description=description, source_image=Path(state["image_path"]),
                    generated=variants, price=command["price"], quantity=requested_initial_quantity,
                    color_name=color_name, color_hex=color_hex,
                    currency=command.get("currency") or settings.product_currency.upper(),
                )
                return {
                    "generated_images": variants,
                    "approval_draft": approval_draft,
                    "result": {
                        "type": "product_approval_ready",
                        "description": description,
                        "images": image_results,
                        "catalog_saved": False,
                        "message": "Your product draft is ready and will be sent to a superadmin for approval. It will not be added to the catalog until approved.",
                    },
                }
            async with AsyncSessionLocal() as db:
                product = await create_draft_product(
                    db,
                    name=str(description.get("subject") or "New product")[:255],
                    description=str(description.get("description") or "Generated from an uploaded product image")[:8000],
                    source_image=Path(state["image_path"]),
                    generated=variants,
                    actor_role=runtime.context.user_role,
                    price=command["price"],
                    quantity=command["quantity"],
                    color_name=color_name,
                    color_hex=color_hex,
                    currency=command.get("currency") or settings.product_currency.upper(),
                    actor_user_id=runtime.context.user_id,
                )
            result = {
                "type": "product_created",
                "description": description,
                "product": serialize_product(product),
                "images": image_results,
                "approval_status": "draft",
                "catalog_saved": True,
            }
        else:
            pending = {
                "source_image_path": str(Path(state["image_path"]).resolve()),
                "description": description,
                "generated": [
                    {"variant": str(item["variant"]), "path": str(Path(item["path"]).resolve())}
                    for item in variants
                ],
                "images": image_results,
            }
            staged_price = command.get("price") if valid_explicit_values else None
            staged_quantity = command.get("quantity") if not command.get("parse_error") else None
            print(f'{staged_quantity=}')
            pending["price"] = staged_price
            pending["quantity"] = staged_quantity
            pending["color_name"] = color_name
            pending["color_hex"] = color_hex
            pending["color_source"] = color_source
            pending["color_confidence"] = detected_color_confidence
            missing = [field for field, value in (("price", staged_price), ("quantity", staged_quantity), ("color_name", color_name), ("color_hex", color_hex)) if value is None]
            if stock_permission_blocked:
                result_message = "Only Admin/Dev accounts can set a positive initial quantity. Merchant selection is not needed until the separate stock action."
            elif command.get("currency_error"):
                pending["price"] = None
                result_message = command["currency_error"]
            elif command.get("parse_error"):
                result_message = "I could not read the supplied values safely. Please enter price and quantity explicitly."
            else:
                result_message = "Please provide product price, quantity and color before I create the product. You will choose a merchant later when you stock it."
            result = {
                "type": "product_creation_pending",
                "description": description,
                "images": image_results,
                "missing_fields": missing,
                "catalog_saved": False,
                "message": result_message,
            }
            return {"pending_product": pending, "generated_images": variants, "result": result}
    else:
        result = {
            "type": "generated",
            "description": description,
            "images": image_results,
            "catalog_saved": False,
            "message": "تم إنشاء الصور للمعاينة فقط. حسابك للقراءة فقط ولا يملك صلاحية إضافة المنتج إلى الكتالوج.",
        }

    return {"generated_images": variants, "result": result}


async def finalize(state: AgentState, runtime: Runtime[AgentContext]):
    result = state.get("result") or {"type": "not_found", "message": "No result was produced."}
    assistant_text = _format_product_text(result)
    # Never let a free-form response model replace a deterministic catalog
    # mutation/clarification outcome with a generic image-match answer.
    if result.get("catalog_update"):
        return {"assistant_text": assistant_text, "result": result}
    memories = state.get("memory_context", [])
    preferred_language = settings.preferred_language.strip().lower()
    if preferred_language.startswith("ar"):
        language_instruction = (
            "اللغة المفضلة للمحادثة هي العربية الفصحى. أجب بالعربية افتراضياً، "
            "ولا تستخدم لغة أخرى إلا إذا طلب المستخدم ذلك صراحة. اكتب الأسعار والكمية "
            "والباركود ورموز SKU كما هي دون تغيير."
        )
    else:
        language_instruction = (
            f"Use {settings.preferred_language} as the default response language. "
            "Switch only when the user explicitly requests another language."
        )
    prompt = (
        "أنت مساعد AI Warehouse لإدارة كتالوج المنتجات. أجب باختصار وبناءً على JSON النتيجة فقط. "
        "لا تغيّر هوية المنتج، ولا تصف المنتج المتشابه على أنه مطابق، ولا تخترع باركود أو أسعاراً أو كميات. "
        + language_instruction
        + " تفضيلات المستخدم المحفوظة: " + "; ".join(memories[:15])
    )
    if result.get("type") == "product_creation_pending":
        return {"assistant_text": _format_product_text(result), "result": result}
    try:
        messages = [("system", prompt)]
        for item in state.get("chat_context", [])[-12:]:
            role = item.get("role")
            if role in {"user", "assistant"}:
                messages.append((role, str(item.get("content", ""))))
        messages.append(("user", json.dumps({
            "user_message": state.get("message", ""),
            "result": result,
        }, ensure_ascii=False)))
        response = await get_chat_model().ainvoke(messages)
        generated_text = _message_content(response)
        if generated_text:
            assistant_text = generated_text
    except Exception:
        # Keep deterministic product result text available if the chat provider is unavailable.
        pass
    return {"assistant_text": assistant_text, "result": result}


async def save_memory(state: AgentState, runtime: Runtime[AgentContext]):
    if not runtime.context.memory_enabled:
        return {}
    user_message = (state.get("message") or "").strip()
    if not user_message:
        return {}
    # Extract only explicit, stable product-search preferences. Do not store
    # sensitive data, identifiers, addresses, credentials, or one-off searches.
    try:
        extraction = await get_chat_model().ainvoke([
            ("system",
             "استخرج التفضيلات الدائمة التي صرّح بها المستخدم صراحة وتساعد في البحث مستقبلاً عن المنتجات، "
             "مثل فئات المنتجات المفضلة أو طريقة عرض النتائج أو معايير البحث المتكررة. لا تستنتج سمات حساسة. "
             "لا تحفظ الأسماء أو بيانات الاتصال أو العناوين أو بيانات الدفع أو كلمات المرور أو المعرّفات "
             "أو طلبات المنتجات المؤقتة. أعد JSON فقط بالشكل "
             "{\"memories\":[{\"content\":\"...\",\"category\":\"...\"}]}. "
             "أعد مصفوفة فارغة إذا لم يذكر المستخدم تفضيلاً دائماً ومفيداً بوضوح."),
            ("human", user_message),
        ])
        content = _message_content(extraction)
        start, end = content.find("{"), content.rfind("}")
        payload = json.loads(content[start:end + 1]) if start >= 0 and end > start else {"memories": []}
        namespace = ("users", runtime.context.user_id, "memories")
        existing = await runtime.store.asearch(namespace, limit=100)
        known = {str(item.value.get("content", "")).strip().casefold() for item in existing}
        for memory in payload.get("memories", [])[:5]:
            value = str(memory.get("content", "")).strip()
            if value and len(value) <= 500 and value.casefold() not in known:
                await runtime.store.aput(namespace, str(uuid4()), {
                    "content": value,
                    "category": str(memory.get("category", "preference"))[:60],
                })
                known.add(value.casefold())
    except Exception:
        # Memory extraction must never make product search fail.
        return {}
    return {}


def build_product_graph(checkpointer, store):
    builder = StateGraph(AgentState, context_schema=AgentContext)
    builder.add_node("load_memory", load_memory)
    builder.add_node("extract_product_command", extract_product_command)
    builder.add_node("database_assistant", database_assistant)
    builder.add_node("decode_barcode", decode_barcode_image)
    builder.add_node("barcode_lookup", barcode_lookup)
    builder.add_node("visual_search", visual_search)
    builder.add_node("verify_candidates", verify_candidates)
    builder.add_node("detect_product_attributes", detect_product_attributes)
    builder.add_node("apply_product_command", apply_product_command)
    builder.add_node("no_match_for_update", no_match_for_update)
    builder.add_node("describe_image", describe_image)
    builder.add_node("generate_images", generate_images)
    builder.add_node("complete_pending_product", complete_pending_product)
    builder.add_node("finalize", finalize)
    builder.add_node("save_memory", save_memory)

    builder.add_edge(START, "load_memory")
    builder.add_edge("load_memory", "extract_product_command")

    def choose_input(state: AgentState):
        if state.get("mode") == "image" and state.get("pending_product") and not state.get("image_path"):
            return "complete_pending_product"
        if state.get("mode") == "database":
            return "database_assistant"
        if state.get("mode") == "barcode":
            return "barcode_lookup" if state.get("barcode") else "decode_barcode"
        return "visual_search"

    builder.add_conditional_edges("extract_product_command", choose_input, {
        "barcode_lookup": "barcode_lookup",
        "decode_barcode": "decode_barcode",
        "visual_search": "visual_search",
        "database_assistant": "database_assistant",
        "complete_pending_product": "complete_pending_product",
    })

    def after_decode(state: AgentState):
        return "barcode_lookup" if state.get("decoded_barcode") else "finalize"

    builder.add_conditional_edges("decode_barcode", after_decode, {
        "barcode_lookup": "barcode_lookup",
        "finalize": "finalize",
    })

    def after_barcode_lookup(state: AgentState):
        command = state.get("product_command") or {}
        photo_receipt = (
            state.get("mode") == "image" and state.get("image_path")
            and command.get("price") is not None and command.get("quantity") is not None
        )
        if state.get("matched_product_id") and command.get("action") in {"create", "update", "sell"}:
            if state.get("image_path") and (command.get("action") == "create" or photo_receipt):
                return "detect_product_attributes"
            return "apply_product_command"
        return "finalize"

    builder.add_conditional_edges("barcode_lookup", after_barcode_lookup, {
        "detect_product_attributes": "detect_product_attributes",
        "apply_product_command": "apply_product_command",
        "finalize": "finalize",
    })

    def after_visual_search(state: AgentState):
        command = state.get("product_command") or {}
        if command.get("needs_clarification"):
            return "apply_product_command"
        if state.get("candidates"):
            return "verify_candidates"
        if command.get("action") in {"update", "sell"}:
            return "no_match_for_update"
        return "describe_image"

    builder.add_conditional_edges("visual_search", after_visual_search, {
        "verify_candidates": "verify_candidates",
        "describe_image": "describe_image",
        "apply_product_command": "apply_product_command",
        "no_match_for_update": "no_match_for_update",
    })

    def after_verify(state: AgentState):
        command = state.get("product_command") or {}
        photo_receipt = (
            state.get("mode") == "image" and state.get("image_path")
            and command.get("price") is not None and command.get("quantity") is not None
        )
        if command.get("needs_clarification"):
            return "apply_product_command"
        if state.get("matched_product_id") and command.get("action") in {"create", "update", "sell"}:
            if command.get("action") == "create" or photo_receipt:
                return "detect_product_attributes"
            return "apply_product_command"
        if command.get("action") in {"update", "sell"}:
            return "no_match_for_update"
        if state.get("result"):
            return "finalize"
        return "describe_image"

    builder.add_conditional_edges("verify_candidates", after_verify, {
        "detect_product_attributes": "detect_product_attributes",
        "apply_product_command": "apply_product_command",
        "no_match_for_update": "no_match_for_update",
        "finalize": "finalize",
        "describe_image": "describe_image",
    })

    builder.add_edge("complete_pending_product", "finalize")
    builder.add_edge("detect_product_attributes", "apply_product_command")
    builder.add_edge("apply_product_command", "finalize")
    builder.add_edge("no_match_for_update", "finalize")
    builder.add_edge("database_assistant", END)
    builder.add_edge("describe_image", "generate_images")
    builder.add_edge("generate_images", "finalize")
    builder.add_edge("finalize", "save_memory")
    builder.add_edge("save_memory", END)

    return builder.compile(checkpointer=checkpointer, store=store)
