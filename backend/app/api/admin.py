# import asyncio
# import logging
# from datetime import datetime, timedelta, timezone
# from pathlib import Path
# import mimetypes
# from uuid import UUID
#
# from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
# from fastapi.encoders import jsonable_encoder
# from fastapi.responses import FileResponse, Response
# from sqlalchemy import and_, func, or_, select, update, text
# from sqlalchemy.ext.asyncio import AsyncSession
# from sqlalchemy.orm import selectinload
#
# from app.api.dependencies import get_current_user, require_admin_or_dev, require_roles, require_superadmin
# from app.core.config import settings
# from app.db.session import AsyncSessionLocal, get_db
# from app.models.entities import AdminNotification, GeneratedReport, Product, ProductProp, ProductBarcode, ProductImage, User, Merchant, ProductMerchantStock, AccountSession, ProductCreationRequest, ChatMessage, Conversation
# from app.schemas.auth import UserRoleUpdate, UserSuperadminUpdate, UserAccessUpdate, ProductApprovalDecline, UserView, MerchantCreate, MerchantUpdate
# from app.services.barcodes import write_code128_svg
# from app.services.catalog import serialize_product, create_draft_product, index_product_images
# from app.services.product_approvals import serialize_approval_request
# from app.services.inventory import merchant_dict, list_product_inventory, serialize_inventory_value_totals
# from app.services.dashboard_metrics import get_user_role_counts
# from app.services.dashboard_realtime import subscribe_dashboard_events
# from app.core.security import decode_access_claims
# import jwt
#
# router = APIRouter(prefix="/api/v1/admin", tags=["Administration"])
# realtime_router = APIRouter(prefix="/api/v1/realtime", tags=["Realtime"] )
# logger = logging.getLogger(__name__)
#
#
# def _approval_reviewer_name(user: User) -> str:
#     # User accounts currently expose email as their account identity; the local
#     # part is the useful display-name fallback until profile names are added.
#     return user.email.split("@", 1)[0]
#
#
# @router.get("/product-approvals/{approval_id}")
# async def get_product_approval(
#     approval_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_superadmin),
# ):
#     request = await db.scalar(select(ProductCreationRequest).where(ProductCreationRequest.id == approval_id))
#     if request is None:
#         raise HTTPException(status_code=404, detail="Product approval request not found")
#     moderator = await db.get(User, request.moderator_user_id)
#     if moderator is None:
#         raise HTTPException(status_code=404, detail="Requesting moderator account no longer exists")
#     try:
#         return {"request": serialize_approval_request(request, moderator)}
#     except (ValueError, OSError) as exc:
#         raise HTTPException(status_code=410, detail="One or more review images are no longer available") from exc
#
#
# @router.get("/product-approvals/{approval_id}/source-image")
# async def get_product_approval_source_image(
#     approval_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_superadmin),
# ):
#     request = await db.get(ProductCreationRequest, approval_id)
#     if request is None:
#         raise HTTPException(status_code=404, detail="Product approval request not found")
#     path = Path(request.source_image_path).resolve()
#     uploads_root = settings.uploads_dir.resolve()
#     media_root = settings.media_dir.resolve()
#     if not path.is_file() or (uploads_root not in path.parents and media_root not in path.parents):
#         raise HTTPException(status_code=404, detail="Original product photo is unavailable")
#     return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "image/jpeg")
#
#
# @router.post("/product-approvals/{approval_id}/confirm")
# async def confirm_product_approval(
#     approval_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_superadmin),
# ):
#     request = await db.scalar(select(ProductCreationRequest).where(
#         ProductCreationRequest.id == approval_id
#     ).with_for_update())
#     if request is None:
#         raise HTTPException(status_code=404, detail="Product approval request not found")
#     if request.status != "pending":
#         raise HTTPException(status_code=409, detail=f"This request has already been {request.status}.")
#     moderator = await db.get(User, request.moderator_user_id)
#     conversation = await db.scalar(select(Conversation).where(
#         Conversation.id == request.conversation_id
#     ).with_for_update())
#     if moderator is None or conversation is None:
#         raise HTTPException(status_code=409, detail="The requesting user or chat conversation is no longer available")
#
#     try:
#         # The decision, new Product, moderator chat message and moderator
#         # notification are committed together. This prevents duplicate product
#         # creation if two superadmins click Confirm at nearly the same time.
#         await db.execute(text("SELECT set_config('app.suppress_product_notifications', 'on', true)"))
#         product = await create_draft_product(
#             db,
#             name=request.product_name,
#             description=request.description,
#             source_image=Path(request.source_image_path),
#             generated=request.generated_images or [],
#             actor_role="admin",
#             price=request.price,
#             quantity=request.quantity,
#             color_name=request.color_name,
#             color_hex=request.color_hex,
#             currency=request.currency,
#             actor_user_id=str(actor.id),
#             commit=False,
#         )
#     except (ValueError, PermissionError, OSError) as exc:
#         await db.rollback()
#         raise HTTPException(status_code=422, detail=f"The product could not be created: {exc}") from exc
#
#     reviewer_name = _approval_reviewer_name(actor)
#     moderator_message_text = (
#         f"Admin {reviewer_name} has accepted your request. The product is now in the database."
#     )
#     request.status = "approved"
#     request.reviewer_user_id = actor.id
#     request.product_id = product.id
#     request.decided_at = datetime.now(timezone.utc)
#     request.rejection_reason = None
#     decision_message = ChatMessage(
#         conversation_id=conversation.id, role="assistant", content=moderator_message_text,
#         response_json={"type": "product_approval_decision", "approval_status": "approved",
#                        "approval_id": str(request.id), "product_id": str(product.id)},
#     )
#     db.add(decision_message)
#     db.add(AdminNotification(
#         recipient_user_id=moderator.id,
#         event_type="product.approval_approved",
#         title="Your product creation request was approved",
#         message=moderator_message_text,
#         resource_type="product_approval", resource_id=request.id,
#         payload={"approval_id": str(request.id), "product_id": str(product.id),
#                  "conversation_id": str(conversation.id), "admin_name": reviewer_name,
#                  "chat_message": moderator_message_text},
#     ))
#     try:
#         await db.commit()
#     except Exception:
#         await db.rollback()
#         raise
#     await index_product_images(product)
#     await db.refresh(request)
#     return {"status": "approved", "approval_id": str(request.id),
#             "product": serialize_product(product), "chat_message": moderator_message_text}
#
#
# @router.post("/product-approvals/{approval_id}/decline")
# async def decline_product_approval(
#     approval_id: UUID,
#     payload: ProductApprovalDecline,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_superadmin),
# ):
#     request = await db.scalar(select(ProductCreationRequest).where(
#         ProductCreationRequest.id == approval_id
#     ).with_for_update())
#     if request is None:
#         raise HTTPException(status_code=404, detail="Product approval request not found")
#     if request.status != "pending":
#         raise HTTPException(status_code=409, detail=f"This request has already been {request.status}.")
#     moderator = await db.get(User, request.moderator_user_id)
#     conversation = await db.scalar(select(Conversation).where(
#         Conversation.id == request.conversation_id
#     ).with_for_update())
#     if moderator is None or conversation is None:
#         raise HTTPException(status_code=409, detail="The requesting user or chat conversation is no longer available")
#
#     reason = (payload.reason or "").strip() or "[Not Applicable]"
#     reviewer_name = _approval_reviewer_name(actor)
#     moderator_message_text = (
#         f"Admin {reviewer_name} has refused your request. Reason: {reason}"
#     )
#     request.status = "rejected"
#     request.reviewer_user_id = actor.id
#     request.rejection_reason = reason
#     request.decided_at = datetime.now(timezone.utc)
#     db.add(ChatMessage(
#         conversation_id=conversation.id, role="assistant", content=moderator_message_text,
#         response_json={"type": "product_approval_decision", "approval_status": "rejected",
#                        "approval_id": str(request.id), "reason": reason},
#     ))
#     db.add(AdminNotification(
#         recipient_user_id=moderator.id,
#         event_type="product.approval_rejected",
#         title="Your product creation request was declined",
#         message=moderator_message_text,
#         resource_type="product_approval", resource_id=request.id,
#         payload={"approval_id": str(request.id), "conversation_id": str(conversation.id),
#                  "admin_name": reviewer_name, "reason": reason,
#                  "chat_message": moderator_message_text},
#     ))
#     await db.commit()
#     return {"status": "rejected", "approval_id": str(request.id),
#             "reason": reason, "chat_message": moderator_message_text}
#
#
# @router.get("/users", response_model=list[UserView])
# async def list_users(
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_roles("admin", "dev")),
# ):
#     users = (await db.scalars(select(User).order_by(User.created_at.desc()))).all()
#     return [UserView(id=str(user.id), email=user.email, phone=user.phone, role=user.role, is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active), created_at=user.created_at) for user in users]
#
#
# @router.get("/users/{user_id}/review", response_model=UserView)
# async def get_user_for_review(
#     user_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_superadmin),
# ):
#     user = await db.get(User, user_id)
#     if user is None:
#         raise HTTPException(status_code=404, detail="User not found")
#     return UserView(
#         id=str(user.id), email=user.email, phone=user.phone, role=user.role,
#         is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active),
#         created_at=user.created_at,
#     )
#
#
# @router.patch("/users/{user_id}/access", response_model=UserView)
# async def update_user_access(
#     user_id: UUID,
#     payload: UserAccessUpdate,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_superadmin),
# ):
#     # Serialize changes to the active superadmin set so concurrent requests
#     # cannot remove the final active superadmin.
#     active_superadmins = (await db.scalars(
#         select(User).where(
#             User.role == "admin", User.is_superadmin.is_(True), User.is_active.is_(True)
#         ).order_by(User.id).with_for_update()
#     )).all()
#     target = await db.scalar(select(User).where(User.id == user_id).with_for_update())
#     if target is None:
#         raise HTTPException(status_code=404, detail="User not found")
#     if target.id == actor.id and (not payload.is_active or payload.role != "admin" or not payload.is_superadmin):
#         raise HTTPException(status_code=409, detail="You cannot deactivate or remove your own superadmin access.")
#     if payload.is_superadmin and payload.role != "admin":
#         raise HTTPException(status_code=422, detail="Only users with the Admin role can be superadmins.")
#
#     desired_superadmin = bool(payload.is_superadmin) if payload.role == "admin" else False
#     loses_active_superadmin = (
#         bool(target.is_active) and target.role == "admin" and bool(target.is_superadmin)
#         and not (payload.is_active and payload.role == "admin" and desired_superadmin)
#     )
#     if loses_active_superadmin and len(active_superadmins) <= 1:
#         raise HTTPException(status_code=409, detail="At least one active superadmin account must remain configured.")
#
#     target.role = payload.role
#     target.is_active = payload.is_active
#     target.is_superadmin = desired_superadmin
#     if not target.is_active:
#         account_session = await db.get(AccountSession, target.id, with_for_update=True)
#         if account_session and account_session.revoked_at is None:
#             account_session.revoked_at = datetime.now(timezone.utc)
#     await db.commit()
#     await db.refresh(target)
#     return UserView(
#         id=str(target.id), email=target.email, phone=target.phone, role=target.role,
#         is_superadmin=bool(target.is_superadmin), is_active=bool(target.is_active),
#         created_at=target.created_at,
#     )
#
#
# @router.patch("/users/{user_id}/role", response_model=UserView)
# async def update_user_role(
#     user_id: UUID,
#     payload: UserRoleUpdate,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_admin_or_dev),
# ):
#     # Lock privileged accounts in a stable order before checking the last-admin
#     # invariant. This prevents two concurrent role changes from demoting the
#     # final Admin/Dev accounts at the same time.
#     privileged_users = (await db.scalars(
#         select(User)
#         .where(User.role.in_(["admin", "dev"]))
#         .order_by(User.id)
#         .with_for_update()
#     )).all()
#
#     user = await db.scalar(
#         select(User).where(User.id == user_id).with_for_update()
#     )
#     if not user:
#         raise HTTPException(status_code=404, detail="User not found")
#
#     if user.is_superadmin and payload.role != "admin":
#         raise HTTPException(status_code=409, detail="A superadmin account must remain an Admin until its superadmin flag is removed.")
#
#     if user.role in {"admin", "dev"} and payload.role not in {"admin", "dev"}:
#         if len(privileged_users) <= 1:
#             raise HTTPException(
#                 status_code=409,
#                 detail="At least one Admin or Dev account must remain in the system.",
#             )
#
#     user.role = payload.role
#     await db.commit()
#     await db.refresh(user)
#     return UserView(id=str(user.id), email=user.email, phone=user.phone, role=user.role, is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active), created_at=user.created_at)
#
#
# @router.patch("/users/{user_id}/superadmin", response_model=UserView)
# async def update_user_superadmin(
#     user_id: UUID,
#     payload: UserSuperadminUpdate,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_roles("dev")),
# ):
#     # Lock the active superadmin set in a stable order so concurrent changes
#     # cannot demote the final two superadmins at the same time.
#     active_superadmins = (await db.scalars(
#         select(User).where(User.role == "admin", User.is_superadmin.is_(True), User.is_active.is_(True))
#         .order_by(User.id).with_for_update()
#     )).all()
#     user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
#     if user is None:
#         raise HTTPException(status_code=404, detail="User not found")
#     if payload.is_superadmin and user.role != "admin":
#         raise HTTPException(status_code=422, detail="Only users with the Admin role can be superadmins.")
#     if user.is_superadmin and not payload.is_superadmin and len(active_superadmins) <= 1:
#         raise HTTPException(status_code=409, detail="At least one superadmin account must remain configured.")
#     user.is_superadmin = payload.is_superadmin
#     await db.commit()
#     await db.refresh(user)
#     return UserView(id=str(user.id), email=user.email, phone=user.phone, role=user.role, is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active), created_at=user.created_at)
#
#
# @router.get("/dashboard")
# async def dashboard_metrics(
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_roles("admin", "dev", "moderator")),
# ):
#     """Return catalog counts for Admin/Dev/Moderator dashboard sessions.
#
#     User counts are added only for Admin and Dev accounts. `in_stock` and
#     `sold_out` are derived from quantity, not the separate
#     publication lifecycle field (`draft`, `active`, `inactive`). `new_products`
#     means products created during the trailing 30 days, including drafts.
#     """
#     now = datetime.now(timezone.utc)
#     period_start = now - timedelta(days=30)
#
#     total_products = int(await db.scalar(select(func.count(Product.id)) ) or 0)
#     in_stock = int(await db.scalar(
#         select(func.count(Product.id)).where(Product.quantity > 0)
#     ) or 0)
#     sold_out = int(await db.scalar(
#         select(func.count(Product.id)).where(Product.quantity == 0)
#     ) or 0)
#     new_products = int(await db.scalar(
#         select(func.count(Product.id)).where(Product.created_at >= period_start)
#     ) or 0)
#
#     # Current on-hand inventory value is price × remaining batch quantity.
#     # Keep currencies grouped; never add EGP, USD, SAR, etc. into one amount.
#     inventory_value_rows = (await db.execute(
#         select(
#             ProductProp.currency,
#             func.sum(ProductProp.price * ProductProp.quantity),
#         )
#         .group_by(ProductProp.currency)
#         .order_by(ProductProp.currency)
#     )).all()
#     inventory_value_by_currency = serialize_inventory_value_totals(inventory_value_rows)
#
#     response = {
#         "generated_at": now.isoformat(),
#         "new_products_period_days": 30,
#         "products": {
#             "total": total_products,
#             "new_last_30_days": new_products,
#             "in_stock": in_stock,
#             "sold_out": sold_out,
#         },
#         "inventory_value_by_currency": inventory_value_by_currency,
#     }
#
#     # Account totals and role distribution are sensitive admin information.
#     # The service returns None for roles that must not receive this data.
#     user_counts = await get_user_role_counts(db, actor.role)
#     if user_counts is not None:
#         response["users"] = user_counts
#     return response
#
#
# @router.get("/products")
# async def admin_list_products(
#     search: str | None = Query(default=None, max_length=160),
#     stock_status: str | None = Query(default=None, pattern="^(in_stock|sold_out)$"),
#     limit: int = Query(default=25, ge=1, le=100),
#     offset: int = Query(default=0, ge=0),
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
# ):
#     """Paginated product list with image, barcode and audit metadata."""
#     conditions = []
#     if search and search.strip():
#         term = f"%{search.strip()}%"
#         conditions.append(or_(
#             Product.name.ilike(term),
#             Product.brand.ilike(term),
#             Product.sku.ilike(term),
#             Product.description.ilike(term),
#         ))
#     if stock_status == "in_stock":
#         conditions.append(Product.quantity > 0)
#     elif stock_status == "sold_out":
#         conditions.append(Product.quantity == 0)
#
#     statement = select(Product).options(
#         selectinload(Product.images), selectinload(Product.barcodes),
#         selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
#     )
#     count_statement = select(func.count(Product.id))
#     if conditions:
#         statement = statement.where(*conditions)
#         count_statement = count_statement.where(*conditions)
#
#     ordered_statement = statement.order_by(Product.created_at.desc(), Product.id.desc()).offset(offset)
#     if actor.role == "normal":
#         # A read-only account may browse the catalog, but receives no aggregate
#         # catalog counts or total-page metric from the admin API.
#         rows = (await db.scalars(ordered_statement.limit(limit + 1))).all()
#         has_more = len(rows) > limit
#         rows = rows[:limit]
#         total = None
#     else:
#         total = int(await db.scalar(count_statement) or 0)
#         rows = (await db.scalars(ordered_statement.limit(limit))).all()
#         has_more = offset + len(rows) < total
#
#     return {
#         "items": [serialize_product(item) for item in rows],
#         "total": total,
#         "limit": limit,
#         "offset": offset,
#         "has_more": has_more,
#     }
#
#
# def _merchant_slug(name: str) -> str:
#     import re
#     value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
#     return value or f"merchant-{UUID(int=0).hex[:8]}"
#
#
# @router.get("/merchants")
# async def list_merchants(
#     include_inactive: bool = Query(default=False),
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_admin_or_dev),
# ):
#     statement = select(Merchant).order_by(Merchant.is_system.asc(), Merchant.name.asc())
#     if not include_inactive:
#         statement = statement.where(Merchant.is_active.is_(True))
#     rows = (await db.scalars(statement)).all()
#     return {"items": [merchant_dict(item) for item in rows]}
#
#
# @router.post("/merchants", status_code=201)
# async def create_merchant(
#     payload: MerchantCreate,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_admin_or_dev),
# ):
#     name = payload.name.strip()
#     duplicate = await db.scalar(select(Merchant.id).where(func.lower(Merchant.name) == name.lower()))
#     if duplicate:
#         raise HTTPException(status_code=409, detail="A merchant with this name already exists.")
#     base_slug = _merchant_slug(name)
#     slug = base_slug
#     suffix = 2
#     while await db.scalar(select(Merchant.id).where(Merchant.slug == slug)) is not None:
#         slug = f"{base_slug}-{suffix}"
#         suffix += 1
#     merchant = Merchant(
#         name=name, slug=slug, merchant_type=payload.merchant_type, is_active=True,
#         is_system=False, contact_name=payload.contact_name,
#         contact_email=str(payload.contact_email) if payload.contact_email else None,
#         contact_phone=payload.contact_phone, notes=payload.notes,
#     )
#     db.add(merchant)
#     try:
#         await db.commit()
#         await db.refresh(merchant)
#     except Exception:
#         await db.rollback()
#         raise
#     return {"merchant": merchant_dict(merchant)}
#
#
# @router.patch("/merchants/{merchant_id}")
# async def update_merchant(
#     merchant_id: UUID,
#     payload: MerchantUpdate,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_admin_or_dev),
# ):
#     merchant = await db.scalar(select(Merchant).where(Merchant.id == merchant_id).with_for_update())
#     if merchant is None:
#         raise HTTPException(status_code=404, detail="Merchant not found")
#     changes = payload.model_dump(exclude_unset=True)
#     if not changes:
#         raise HTTPException(status_code=422, detail="Provide a merchant field to update")
#     if merchant.is_system and "name" in changes:
#         raise HTTPException(status_code=409, detail="System merchants cannot be renamed.")
#     if "name" in changes and changes["name"] is not None:
#         new_name = changes["name"].strip()
#         duplicate = await db.scalar(select(Merchant.id).where(
#             func.lower(Merchant.name) == new_name.lower(), Merchant.id != merchant.id
#         ))
#         if duplicate:
#             raise HTTPException(status_code=409, detail="A merchant with this name already exists.")
#         merchant.name = new_name
#         if not merchant.is_system:
#             base_slug = _merchant_slug(new_name)
#             slug = base_slug
#             suffix = 2
#             while await db.scalar(select(Merchant.id).where(Merchant.slug == slug, Merchant.id != merchant.id)) is not None:
#                 slug = f"{base_slug}-{suffix}"
#                 suffix += 1
#             merchant.slug = slug
#     for field in ("merchant_type", "is_active", "contact_name", "contact_email", "contact_phone", "notes"):
#         if field in changes:
#             setattr(merchant, field, changes[field])
#     if merchant.is_system and merchant.slug == "legacy-unassigned":
#         merchant.is_active = False
#     await db.commit()
#     await db.refresh(merchant)
#     return {"merchant": merchant_dict(merchant)}
#
#
# @router.get("/products/{product_id}/inventory")
# async def product_inventory(
#     product_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
# ):
#     product = await db.get(Product, product_id)
#     if product is None:
#         raise HTTPException(status_code=404, detail="Product not found")
#     items = await list_product_inventory(db, product_id)
#     return {"product_id": str(product_id), "total_quantity": int(product.quantity or 0), "items": items}
#
#
# @router.get("/merchants/{merchant_id}/inventory")
# async def merchant_inventory(
#     merchant_id: UUID,
#     limit: int = Query(default=50, ge=1, le=200),
#     offset: int = Query(default=0, ge=0),
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_admin_or_dev),
# ):
#     merchant = await db.get(Merchant, merchant_id)
#     if merchant is None:
#         raise HTTPException(status_code=404, detail="Merchant not found")
#     rows = (await db.execute(
#         select(ProductMerchantStock, Product, ProductProp)
#         .join(Product, Product.id == ProductMerchantStock.product_id)
#         .join(ProductProp, ProductProp.id == ProductMerchantStock.product_prop_id)
#         .where(ProductMerchantStock.merchant_id == merchant_id)
#         .order_by(Product.name.asc(), ProductProp.created_at.asc(), ProductProp.id.asc())
#         .offset(offset).limit(limit)
#     )).all()
#     return {
#         "merchant": merchant_dict(merchant),
#         "items": [{"product_id": str(product.id), "product_prop_id": str(prop.id), "name": product.name, "sku": product.sku,
#                    "brand": product.brand, "price": format(prop.price, ".2f"), "currency": prop.currency,
#                    "color_name": prop.color_name, "color_hex": prop.color_hex,
#                    "batch_created_at": prop.created_at.isoformat() if prop.created_at else None,
#                    "product_quantity": int(product.quantity or 0), "batch_quantity": int(prop.quantity or 0),
#                    "merchant_quantity": int(stock.quantity)}
#                   for stock, product, prop in rows],
#         "limit": limit, "offset": offset,
#     }
#
#
# def _safe_managed_file(raw_path: str, root: Path) -> Path:
#     """Resolve a DB-managed path and fail closed outside its storage root."""
#     resolved_root = root.resolve()
#     resolved_path = Path(raw_path).resolve()
#     if resolved_root not in resolved_path.parents or not resolved_path.is_file():
#         raise HTTPException(status_code=404, detail="Product file not found")
#     return resolved_path
#
#
# @router.get("/products/{product_id}/images/{image_id}/download")
# async def download_product_image(
#     product_id: UUID,
#     image_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
# ):
#     image = await db.scalar(select(ProductImage).where(
#         ProductImage.id == image_id,
#         ProductImage.product_id == product_id,
#     ))
#     if image is None:
#         raise HTTPException(status_code=404, detail="Product image not found")
#     path = _safe_managed_file(image.image_path, settings.media_dir)
#     media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
#     return FileResponse(path, media_type=media_type, filename=path.name)
#
#
# @router.get("/products/{product_id}/barcode/preview")
# async def preview_product_barcode(
#     product_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
# ):
#     barcode = await db.scalar(select(ProductBarcode).where(
#         ProductBarcode.product_id == product_id,
#         ProductBarcode.is_primary.is_(True),
#     ))
#     if barcode is None:
#         raise HTTPException(status_code=404, detail="Product barcode not found")
#     path = None
#     if barcode.file_path:
#         try:
#             path = _safe_managed_file(barcode.file_path, settings.barcodes_dir)
#         except HTTPException:
#             path = None
#     if path is None:
#         path = write_code128_svg(barcode.value, str(product_id))
#     return Response(content=path.read_text(encoding="utf-8"), media_type="image/svg+xml")
#
#
# @router.get("/products/{product_id}/barcode/download")
# async def download_product_barcode(
#     product_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
# ):
#     barcode = await db.scalar(select(ProductBarcode).where(
#         ProductBarcode.product_id == product_id,
#         ProductBarcode.is_primary.is_(True),
#     ))
#     if barcode is None:
#         raise HTTPException(status_code=404, detail="Product barcode not found")
#
#     # External barcodes may not have a stored SVG. Render the stored identifier
#     # as a Code 128 download in that case; the displayed barcode value remains
#     # the exact database value. Never trust a path supplied by the browser.
#     path = None
#     if barcode.file_path:
#         try:
#             path = _safe_managed_file(barcode.file_path, settings.barcodes_dir)
#         except HTTPException:
#             path = None
#     if path is None:
#         path = write_code128_svg(barcode.value, str(product_id))
#     return FileResponse(
#         path,
#         media_type="image/svg+xml",
#         filename=f"barcode-{barcode.value}.svg",
#     )
#
#
# @router.get("/reports/{report_id}/download/{file_format}")
# async def download_activity_report(
#     report_id: UUID,
#     file_format: str,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(require_admin_or_dev),
# ):
#     """Download one of the report artifacts belonging to the current Admin/Dev."""
#     field_by_format = {
#         "pdf": ("pdf_path", "application/pdf", "catalogai-product-activity.pdf"),
#         "xlsx": ("xlsx_path", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "catalogai-product-activity.xlsx"),
#         "png": ("chart_path", "image/png", "catalogai-product-activity-chart.png"),
#     }
#     selected = field_by_format.get(file_format.lower())
#     if selected is None:
#         raise HTTPException(status_code=404, detail="Unsupported report format")
#     report = await db.scalar(select(GeneratedReport).where(
#         GeneratedReport.id == report_id,
#         GeneratedReport.owner_user_id == actor.id,
#     ))
#     if report is None:
#         raise HTTPException(status_code=404, detail="Report not found")
#     field_name, media_type, filename = selected
#     raw_path = getattr(report, field_name)
#     path = Path(raw_path).resolve()
#     reports_root = settings.reports_dir.resolve()
#     if reports_root not in path.parents or not path.is_file():
#         raise HTTPException(status_code=404, detail="Report artifact is no longer available")
#     return FileResponse(path, media_type=media_type, filename=filename)
#
#
# # Notifications are persisted per recipient in PostgreSQL. PostgreSQL NOTIFY
# # carries a compact recipient hint; the WebSocket fetches the authorized payload
# # from this table so delivery works across workers and replicas.
# def _notification_dict(item: AdminNotification) -> dict:
#     return {
#         "id": str(item.id),
#         "event_type": item.event_type,
#         "title": item.title,
#         "message": item.message,
#         "resource_type": item.resource_type,
#         "resource_id": str(item.resource_id) if item.resource_id else None,
#         "payload": item.payload or {},
#         "created_at": item.created_at.isoformat() if item.created_at else None,
#         "read_at": item.read_at.isoformat() if item.read_at else None,
#     }
#
#
# @router.get("/notifications")
# async def list_notifications(
#     limit: int = Query(default=30, ge=1, le=100),
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(get_current_user),
# ):
#     rows = (await db.scalars(
#         select(AdminNotification)
#         .where(AdminNotification.recipient_user_id == actor.id)
#         .order_by(AdminNotification.created_at.desc(), AdminNotification.id.desc())
#         .limit(limit)
#     )).all()
#     unread_count = int(await db.scalar(
#         select(func.count(AdminNotification.id)).where(
#             AdminNotification.recipient_user_id == actor.id,
#             AdminNotification.read_at.is_(None),
#         )
#     ) or 0)
#     # The cursor is always returned, including an empty inbox, to close the
#     # race between loading the inbox and opening its WebSocket connection.
#     cursor_row = rows[0] if rows else None
#     cursor_time = cursor_row.created_at if cursor_row else datetime.now(timezone.utc)
#     cursor_id = cursor_row.id if cursor_row else UUID(int=0)
#     cursor = f"{cursor_time.isoformat()}|{cursor_id}"
#     return {
#         "items": [_notification_dict(item) for item in rows],
#         "unread_count": unread_count,
#         "cursor": cursor,
#     }
#
#
# @router.patch("/notifications/{notification_id}/read")
# async def mark_notification_read(
#     notification_id: UUID,
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(get_current_user),
# ):
#     item = await db.scalar(select(AdminNotification).where(
#         AdminNotification.id == notification_id,
#         AdminNotification.recipient_user_id == actor.id,
#     ))
#     if item is None:
#         raise HTTPException(status_code=404, detail="Notification not found")
#     if item.read_at is None:
#         item.read_at = datetime.now(timezone.utc)
#         await db.commit()
#     return {"notification": _notification_dict(item)}
#
#
# @router.post("/notifications/read-all")
# async def mark_all_notifications_read(
#     db: AsyncSession = Depends(get_db),
#     actor: User = Depends(get_current_user),
# ):
#     await db.execute(
#         update(AdminNotification)
#         .where(
#             AdminNotification.recipient_user_id == actor.id,
#             AdminNotification.read_at.is_(None),
#         )
#         .values(read_at=datetime.now(timezone.utc))
#     )
#     await db.commit()
#     return {"status": "ok"}
#
#
# def _parse_notification_cursor(raw: str | None) -> tuple[datetime, UUID]:
#     if not raw:
#         return datetime.now(timezone.utc) - timedelta(days=1), UUID(int=0)
#     try:
#         timestamp, notification_id = raw.rsplit("|", 1)
#         parsed_time = datetime.fromisoformat(timestamp)
#         if parsed_time.tzinfo is None:
#             parsed_time = parsed_time.replace(tzinfo=timezone.utc)
#         return parsed_time, UUID(notification_id)
#     except (ValueError, TypeError):
#         return datetime.now(timezone.utc), UUID(int=0)
#
#
# @router.websocket("/notifications/ws")
# @realtime_router.websocket("/ws")
# async def notifications_websocket(websocket: WebSocket, since: str | None = None):
#     """Authenticated realtime RPC and push channel for dashboard + chat metadata.
#
#     The socket carries actual dashboard/user/notification/conversation data.
#     PostgreSQL NOTIFY events push committed changes; there is no periodic data
#     polling and no client HTTP GET round-trip after a WebSocket event.
#     """
#     origin = websocket.headers.get("origin")
#     if origin and origin.rstrip("/") not in {item.rstrip("/") for item in settings.origins}:
#         await websocket.close(code=4403)
#         return
#
#     token = websocket.cookies.get("aiw_session")
#     if not token:
#         await websocket.close(code=4401)
#         return
#     try:
#         claims = decode_access_claims(token)
#         user_id = UUID(claims["sub"])
#         session_id = str(claims.get("jti"))
#     except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
#         await websocket.close(code=4401)
#         return
#
#     async with AsyncSessionLocal() as db:
#         user = await db.get(User, user_id)
#         account_session = await db.get(AccountSession, user_id)
#         if (
#             user is None or not bool(user.is_active) or account_session is None
#             or account_session.revoked_at is not None
#             or str(account_session.session_id) != session_id
#             or account_session.expires_at <= datetime.now(timezone.utc)
#             or user.role not in {"admin", "dev", "moderator", "normal"}
#         ):
#             await websocket.close(code=4401)
#             return
#         recipient_role = user.role
#
#     cursor_time, cursor_id = _parse_notification_cursor(since)
#     dashboard_events: asyncio.Queue[dict] = asyncio.Queue(maxsize=250)
#     event_subscription = None
#     receive_task: asyncio.Task | None = None
#     try:
#         event_subscription = await subscribe_dashboard_events(dashboard_events)
#     except Exception:
#         await websocket.close(code=1013)
#         return
#
#     async def send_command_error(command_id: str | None, message: str) -> None:
#         await websocket.send_json({
#             "type": "command_error", "command_id": command_id, "message": message,
#         })
#
#     async def execute_command(payload: dict) -> None:
#         nonlocal cursor_time, cursor_id, recipient_role
#         command_id = str(payload.get("command_id", ""))[:100]
#         command_type = str(payload.get("type", ""))
#         try:
#             async with AsyncSessionLocal() as db:
#                 actor = await db.get(User, user_id)
#                 account_session = await db.get(AccountSession, user_id)
#                 if (
#                     actor is None or not bool(actor.is_active) or account_session is None
#                     or account_session.revoked_at is not None
#                     or str(account_session.session_id) != session_id
#                     or account_session.expires_at <= datetime.now(timezone.utc)
#                 ):
#                     await websocket.close(code=4401)
#                     raise WebSocketDisconnect(code=4401)
#                 recipient_role = actor.role
#
#                 if command_type == "dashboard.snapshot":
#                     if actor.role not in {"admin", "dev", "moderator"}:
#                         raise HTTPException(status_code=403, detail="Dashboard access is restricted to Admin, Dev and Moderator accounts")
#                     result = await dashboard_metrics(db, actor)
#                 elif command_type == "users.list":
#                     if actor.role not in {"admin", "dev"}:
#                         raise HTTPException(status_code=403, detail="Users directory is restricted to Admin and Dev accounts")
#                     result = await list_users(db, actor)
#                 elif command_type == "notifications.list":
#                     result = await list_notifications(
#                         limit=max(1, min(int(payload.get("limit", 50)), 100)), db=db, actor=actor
#                     )
#                     cursor_time, cursor_id = _parse_notification_cursor(result.get("cursor"))
#                 elif command_type == "notifications.mark_read":
#                     notification_id = UUID(str(payload.get("notification_id", "")))
#                     result = await mark_notification_read(notification_id, db=db, actor=actor)
#                 elif command_type == "notifications.read_all":
#                     result = await mark_all_notifications_read(db=db, actor=actor)
#                     unread_remaining = int(await db.scalar(
#                         select(func.count(AdminNotification.id)).where(
#                             AdminNotification.recipient_user_id == actor.id,
#                             AdminNotification.read_at.is_(None),
#                         )
#                     ) or 0)
#                     result = {"status": "ok", "unread_count": unread_remaining}
#                 elif command_type.startswith(("products.", "merchants.", "users.", "product_approval.")):
#                     # Administrative/catalog reads and JSON mutations use the
#                     # authenticated WebSocket RPC channel. Binary uploads and
#                     # downloads intentionally remain HTTP streams.
#                     from app.api import products as products_api
#                     from app.schemas.auth import (
#                         MerchantCreate, MerchantUpdate, ProductApprovalDecline,
#                         ProductCreate, ProductPropCreate, ProductPropUpdate,
#                         ProductStockReceive, ProductUpdate, UserAccessUpdate,
#                         UserSuperadminUpdate,
#                     )
#
#                     def require_admin_superadmin() -> None:
#                         if actor.role != "admin" or not bool(actor.is_superadmin):
#                             raise HTTPException(status_code=403, detail="Only Admin superadmins can perform this action")
#
#                     def require_admin_dev() -> None:
#                         if actor.role not in {"admin", "dev"}:
#                             raise HTTPException(status_code=403, detail="This operation is restricted to Admin and Dev accounts")
#
#                     def require_product_editor_ws() -> None:
#                         if actor.role not in {"admin", "dev", "moderator"}:
#                             raise HTTPException(status_code=403, detail="Your account cannot edit products")
#
#                     if command_type == "products.list":
#                         result = await admin_list_products(
#                             search=str(payload.get("search") or "") or None,
#                             stock_status=str(payload.get("stock_status") or "") or None,
#                             limit=max(1, min(int(payload.get("limit", 25)), 100)),
#                             offset=max(0, int(payload.get("offset", 0))), db=db, actor=actor,
#                         )
#                     elif command_type == "products.inventory":
#                         product_id = UUID(str(payload.get("product_id", "")))
#                         result = await product_inventory(product_id, db=db, actor=actor)
#                     elif command_type == "products.create":
#                         require_product_editor_ws()
#                         model = ProductCreate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id"}})
#                         result = await products_api.create_product(model, db=db, user=actor)
#                     elif command_type == "products.update":
#                         require_product_editor_ws()
#                         product_id = str(payload.get("product_id", ""))
#                         model = ProductUpdate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "product_id"}})
#                         result = await products_api.update_product(product_id, model, db=db, user=actor)
#                     elif command_type == "products.delete":
#                         require_admin_dev()
#                         product_id = str(UUID(str(payload.get("product_id", ""))))
#                         await products_api.delete_product(product_id, db=db, user=actor)
#                         result = {"status": "deleted", "product_id": product_id}
#                     elif command_type == "products.receive_stock":
#                         require_admin_dev()
#                         product_id = UUID(str(payload.get("product_id", "")))
#                         model = ProductStockReceive.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "product_id"}})
#                         result = await products_api.receive_product_stock(product_id, model, db=db, user=actor)
#                     elif command_type == "products.create_batch":
#                         require_product_editor_ws()
#                         product_id = UUID(str(payload.get("product_id", "")))
#                         model = ProductPropCreate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "product_id"}})
#                         result = await products_api.add_product_prop(product_id, model, db=db, user=actor)
#                     elif command_type == "products.update_batch":
#                         require_product_editor_ws()
#                         product_id = UUID(str(payload.get("product_id", "")))
#                         prop_id = UUID(str(payload.get("product_prop_id", "")))
#                         model = ProductPropUpdate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "product_id", "product_prop_id"}})
#                         result = await products_api.edit_product_prop(product_id, prop_id, model, db=db, user=actor)
#                     elif command_type == "merchants.list":
#                         require_admin_dev()
#                         result = await list_merchants(
#                             include_inactive=bool(payload.get("include_inactive", False)), db=db, actor=actor
#                         )
#                     elif command_type == "merchants.create":
#                         require_admin_dev()
#                         model = MerchantCreate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id"}})
#                         result = await create_merchant(model, db=db, actor=actor)
#                     elif command_type == "merchants.update":
#                         require_admin_dev()
#                         merchant_id = UUID(str(payload.get("merchant_id", "")))
#                         model = MerchantUpdate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "merchant_id"}})
#                         result = await update_merchant(merchant_id, model, db=db, actor=actor)
#                     elif command_type == "merchants.inventory":
#                         require_admin_dev()
#                         merchant_id = UUID(str(payload.get("merchant_id", "")))
#                         result = await merchant_inventory(
#                             merchant_id, limit=max(1, min(int(payload.get("limit", 50)), 200)),
#                             offset=max(0, int(payload.get("offset", 0))), db=db, actor=actor,
#                         )
#                     elif command_type == "users.get_for_review":
#                         require_admin_superadmin()
#                         user_id_value = UUID(str(payload.get("user_id", "")))
#                         result = await get_user_for_review(user_id_value, db=db, actor=actor)
#                     elif command_type == "users.update_access":
#                         require_admin_superadmin()
#                         user_id_value = UUID(str(payload.get("user_id", "")))
#                         model = UserAccessUpdate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "user_id"}})
#                         result = await update_user_access(user_id_value, model, db=db, actor=actor)
#                     elif command_type == "users.update_role":
#                         require_admin_dev()
#                         from app.schemas.auth import UserRoleUpdate
#                         user_id_value = UUID(str(payload.get("user_id", "")))
#                         model = UserRoleUpdate.model_validate({"role": payload.get("role")})
#                         result = await update_user_role(user_id_value, model, db=db, actor=actor)
#                     elif command_type == "users.update_superadmin":
#                         if actor.role != "dev":
#                             raise HTTPException(status_code=403, detail="Only Dev accounts may change the superadmin flag")
#                         user_id_value = UUID(str(payload.get("user_id", "")))
#                         model = UserSuperadminUpdate.model_validate({"is_superadmin": payload.get("is_superadmin", False)})
#                         result = await update_user_superadmin(user_id_value, model, db=db, actor=actor)
#                     elif command_type == "product_approval.get":
#                         require_admin_superadmin()
#                         approval_id = UUID(str(payload.get("approval_id", "")))
#                         result = await get_product_approval(approval_id, db=db, actor=actor)
#                     elif command_type == "product_approval.confirm":
#                         require_admin_superadmin()
#                         approval_id = UUID(str(payload.get("approval_id", "")))
#                         result = await confirm_product_approval(approval_id, db=db, actor=actor)
#                     elif command_type == "product_approval.decline":
#                         require_admin_superadmin()
#                         approval_id = UUID(str(payload.get("approval_id", "")))
#                         model = ProductApprovalDecline.model_validate({"reason": payload.get("reason")})
#                         result = await decline_product_approval(approval_id, model, db=db, actor=actor)
#                     else:
#                         raise HTTPException(status_code=422, detail="Unsupported administrative realtime command")
#                 elif command_type.startswith("memory."):
#                     # Personal memory settings and memory retrieval are small
#                     # request/response operations and use the same authenticated
#                     # realtime command channel as the chat workspace.
#                     from app.api import memory as memory_api
#                     from app.schemas.auth import MemorySettingsPatch
#
#                     if command_type == "memory.settings.get":
#                         result = await memory_api.get_memory_settings(db=db, user=actor)
#                     elif command_type == "memory.settings.update":
#                         model = MemorySettingsPatch.model_validate({"enabled": payload.get("enabled", False)})
#                         result = await memory_api.patch_memory_settings(model, db=db, user=actor)
#                     elif command_type == "memory.list":
#                         result = await memory_api.list_memories(request=websocket, user=actor)
#                     elif command_type == "memory.delete":
#                         await memory_api.delete_memory(str(payload.get("memory_id", "")), request=websocket, user=actor)
#                         result = {"status": "deleted"}
#                     elif command_type == "memory.clear":
#                         await memory_api.clear_memories(request=websocket, user=actor)
#                         result = {"status": "cleared"}
#                     else:
#                         raise HTTPException(status_code=422, detail="Unsupported memory realtime command")
#                 elif command_type.startswith("conversation."):
#                     # Conversation list/detail/create/delete and text-only AI
#                     # turns are RPC commands on this socket. Image/file payloads
#                     # remain multipart HTTP uploads to avoid base64 expansion.
#                     from app.api import chat as chat_api
#
#                     if command_type == "conversation.list":
#                         result = await chat_api.list_conversations(
#                             limit=max(1, min(int(payload.get("limit", 50)), 100)), db=db, user=actor
#                         )
#                     elif command_type == "conversation.get":
#                         conversation_id = UUID(str(payload.get("conversation_id", "")))
#                         result = await chat_api.get_conversation(conversation_id, db=db, user=actor)
#                     elif command_type == "conversation.create":
#                         result = await chat_api.create_conversation(
#                             {"title": str(payload.get("title") or "New conversation")}, db=db, user=actor
#                         )
#                     elif command_type == "conversation.delete":
#                         conversation_id = UUID(str(payload.get("conversation_id", "")))
#                         result = await chat_api.delete_conversation(
#                             conversation_id, request=websocket, db=db, user=actor
#                         )
#                     elif command_type == "conversation.send_text":
#                         conversation_id = UUID(str(payload.get("conversation_id", "")))
#                         raw_message = payload.get("message", "")
#                         if not isinstance(raw_message, str):
#                             raise HTTPException(status_code=422, detail="Message must be text")
#                         barcode = payload.get("barcode")
#                         if barcode is not None and not isinstance(barcode, str):
#                             raise HTTPException(status_code=422, detail="Barcode must be text")
#                         message_id_raw = payload.get("message_id")
#                         message_id = UUID(str(message_id_raw)) if message_id_raw else None
#                         mode = str(payload.get("mode", "image"))
#                         result = await chat_api.send_message(
#                             conversation_id, websocket, raw_message, mode, barcode,
#                             None, message_id, db, actor,
#                         )
#                     elif command_type == "dev_assistant.command":
#                         if actor.role != "dev":
#                             raise HTTPException(status_code=403, detail="The Dev assistant is available only to Dev accounts")
#                         from app.api.dev_assistant import DevAssistantCommand, execute_voice_command
#                         raw_command = payload.get("command", "")
#                         language = payload.get("language", "ar")
#                         if not isinstance(raw_command, str) or language not in {"ar", "en"}:
#                             raise HTTPException(status_code=422, detail="Invalid Dev assistant command")
#                         conversation_raw = payload.get("conversation_id")
#                         request_model = DevAssistantCommand(
#                             command=raw_command, language=language,
#                             conversation_id=UUID(str(conversation_raw)) if conversation_raw else None,
#                         )
#                         result = await execute_voice_command(request_model, db=db, user=actor)
#                     else:
#                         raise HTTPException(status_code=422, detail="Unsupported conversation command")
#                 else:
#                     raise HTTPException(status_code=422, detail="Unsupported realtime command")
#
#             await websocket.send_json({
#                 "type": "command_result", "command_id": command_id,
#                 "result": jsonable_encoder(result),
#             })
#         except WebSocketDisconnect:
#             raise
#         except HTTPException as exc:
#             if exc.status_code == 401:
#                 await websocket.close(code=4401)
#                 raise WebSocketDisconnect(code=4401)
#             await send_command_error(command_id, str(exc.detail))
#         except (ValueError, TypeError) as exc:
#             await send_command_error(command_id, f"Invalid command payload: {exc}")
#         except Exception:
#             logger.exception("Realtime WebSocket command failed: %s", command_type)
#             await send_command_error(command_id, "The realtime command could not be completed")
#
#     try:
#         await websocket.accept()
#         await websocket.send_json({"type": "ready", "protocol": "catalogai.realtime.v1"})
#         receive_task = asyncio.create_task(websocket.receive_json())
#         last_heartbeat = asyncio.get_running_loop().time()
#
#         while True:
#             event_task = asyncio.create_task(dashboard_events.get())
#             done, _pending = await asyncio.wait(
#                 {receive_task, event_task}, timeout=25, return_when=asyncio.FIRST_COMPLETED
#             )
#
#             if receive_task in done:
#                 payload = receive_task.result()
#                 receive_task = asyncio.create_task(websocket.receive_json())
#                 if isinstance(payload, dict):
#                     await execute_command(payload)
#                 else:
#                     await send_command_error(None, "Realtime commands must be JSON objects")
#             else:
#                 event_task.cancel()
#                 await asyncio.gather(event_task, return_exceptions=True)
#
#             pending_events: list[dict] = []
#             if event_task in done:
#                 pending_events.append(event_task.result())
#             while not dashboard_events.empty():
#                 try:
#                     pending_events.append(dashboard_events.get_nowait())
#                 except asyncio.QueueEmpty:
#                     break
#
#             if pending_events:
#                 # A role change can affect both authorization and which data
#                 # the socket may continue to receive.
#                 if any(item.get("entity") == "users" for item in pending_events):
#                     async with AsyncSessionLocal() as db:
#                         current_user = await db.get(User, user_id)
#                         current_session = await db.get(AccountSession, user_id)
#                         if (
#                             current_user is None or not bool(current_user.is_active)
#                             or current_session is None or current_session.revoked_at is not None
#                             or str(current_session.session_id) != session_id
#                             or current_session.expires_at <= datetime.now(timezone.utc)
#                         ):
#                             await websocket.close(code=4401)
#                             return
#                         recipient_role = current_user.role
#
#                 recipient_events = [
#                     item for item in pending_events
#                     if item.get("audience") == "recipient"
#                     and str(item.get("recipient_user_id")) == str(user_id)
#                 ]
#                 owner_events = [
#                     item for item in pending_events
#                     if item.get("audience") == "owner"
#                     and str(item.get("owner_user_id")) == str(user_id)
#                 ]
#                 visible_dashboard_events = [
#                     item for item in pending_events
#                     if (
#                         item.get("audience") == "dashboard"
#                         and recipient_role in {"admin", "dev", "moderator"}
#                     ) or (
#                         item.get("audience") == "admins"
#                         and recipient_role in {"admin", "dev"}
#                     )
#                 ]
#
#                 for _event in recipient_events:
#                     # The trigger carries only recipient identity and entity;
#                     # notification body is fetched server-side for this user.
#                     async with AsyncSessionLocal() as db:
#                         statement = (
#                             select(AdminNotification)
#                             .where(
#                                 AdminNotification.recipient_user_id == user_id,
#                                 or_(
#                                     AdminNotification.created_at > cursor_time,
#                                     and_(AdminNotification.created_at == cursor_time,
#                                          AdminNotification.id > cursor_id),
#                                 ),
#                             )
#                             .order_by(AdminNotification.created_at.asc(), AdminNotification.id.asc())
#                             .limit(100)
#                         )
#                         new_notifications = (await db.scalars(statement)).all()
#                         for item in new_notifications:
#                             await websocket.send_json({
#                                 "type": "notification", "notification": _notification_dict(item),
#                             })
#                             cursor_time, cursor_id = item.created_at, item.id
#
#                 for item in owner_events:
#                     await websocket.send_json({
#                         "type": "conversation_changed",
#                         "conversation_id": str(item.get("conversation_id", "")),
#                         "operation": item.get("operation", "UPDATE"),
#                     })
#
#                 if visible_dashboard_events:
#                     async with AsyncSessionLocal() as db:
#                         current_user = await db.get(User, user_id)
#                         if current_user and current_user.role in {"admin", "dev", "moderator"}:
#                             snapshot = await dashboard_metrics(db, current_user)
#                             await websocket.send_json({
#                                 "type": "dashboard.snapshot", "metrics": jsonable_encoder(snapshot),
#                                 "generated_at": datetime.now(timezone.utc).isoformat(),
#                             })
#                             if (
#                                 current_user.role in {"admin", "dev"}
#                                 and any(item.get("entity") == "users" for item in visible_dashboard_events)
#                             ):
#                                 users = await list_users(db, current_user)
#                                 await websocket.send_json({
#                                     "type": "users.snapshot", "users": jsonable_encoder(users),
#                                 })
#                     changed_entities = {str(item.get("entity")) for item in visible_dashboard_events}
#                     if changed_entities.intersection({"products", "product_props", "product_merchant_stocks", "stock_movements", "product_images", "product_barcodes"}):
#                         await websocket.send_json({
#                             "type": "products.changed",
#                             "entities": sorted(changed_entities),
#                             "generated_at": datetime.now(timezone.utc).isoformat(),
#                         })
#                     if "merchants" in changed_entities:
#                         await websocket.send_json({
#                             "type": "merchants.changed",
#                             "generated_at": datetime.now(timezone.utc).isoformat(),
#                         })
#                     if "product_creation_requests" in changed_entities and recipient_role == "admin":
#                         async with AsyncSessionLocal() as db:
#                             current_user = await db.get(User, user_id)
#                             if current_user and bool(current_user.is_superadmin):
#                                 await websocket.send_json({
#                                     "type": "product_approvals.changed",
#                                     "generated_at": datetime.now(timezone.utc).isoformat(),
#                                 })
#                     await websocket.send_json({
#                         "type": "dashboard_changed",
#                         "events": visible_dashboard_events[-25:],
#                         "generated_at": datetime.now(timezone.utc).isoformat(),
#                     })
#
#             loop_time = asyncio.get_running_loop().time()
#             if loop_time - last_heartbeat >= 25:
#                 await websocket.send_json({
#                     "type": "heartbeat", "server_time": datetime.now(timezone.utc).isoformat(),
#                 })
#                 last_heartbeat = loop_time
#     except WebSocketDisconnect:
#         return
#     except Exception:
#         try:
#             await websocket.close(code=1011)
#         except Exception:
#             pass
#     finally:
#         if receive_task is not None and not receive_task.done():
#             receive_task.cancel()
#             await asyncio.gather(receive_task, return_exceptions=True)
#         if event_subscription is not None:
#             try:
#                 await event_subscription.close()
#             except Exception:
#                 pass
#


import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
import mimetypes
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, Response
from sqlalchemy import and_, func, or_, select, update, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_current_user, require_admin_or_dev, require_roles, require_superadmin
from app.core.config import settings
from app.db.session import AsyncSessionLocal, get_db
from app.models.entities import AdminNotification, GeneratedReport, Product, ProductProp, ProductBarcode, ProductImage, User, Merchant, ProductMerchantStock, AccountSession, ProductCreationRequest, ChatMessage, Conversation
from app.schemas.auth import UserRoleUpdate, UserSuperadminUpdate, UserAccessUpdate, ProductApprovalDecline, UserView, MerchantCreate, MerchantUpdate
from app.services.barcodes import write_code128_svg
from app.services.catalog import serialize_product, create_draft_product, index_product_images
from app.services.product_approvals import serialize_approval_request
from app.services.inventory import merchant_dict, list_product_inventory, serialize_inventory_value_totals
from app.services.dashboard_metrics import get_user_role_counts
from app.services.dashboard_realtime import subscribe_dashboard_events
from app.core.security import decode_access_claims
import jwt

router = APIRouter(prefix="/api/v1/admin", tags=["Administration"])
realtime_router = APIRouter(prefix="/api/v1/realtime", tags=["Realtime"] )
logger = logging.getLogger(__name__)


def _approval_reviewer_name(user: User) -> str:
    # User accounts currently expose email as their account identity; the local
    # part is the useful display-name fallback until profile names are added.
    return user.email.split("@", 1)[0]


@router.get("/product-approvals/{approval_id}")
async def get_product_approval(
    approval_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_superadmin),
):
    request = await db.scalar(select(ProductCreationRequest).where(ProductCreationRequest.id == approval_id))
    if request is None:
        raise HTTPException(status_code=404, detail="Product approval request not found")
    moderator = await db.get(User, request.moderator_user_id)
    if moderator is None:
        raise HTTPException(status_code=404, detail="Requesting moderator account no longer exists")
    try:
        return {"request": serialize_approval_request(request, moderator)}
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=410, detail="One or more review images are no longer available") from exc


@router.get("/product-approvals/{approval_id}/source-image")
async def get_product_approval_source_image(
    approval_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_superadmin),
):
    request = await db.get(ProductCreationRequest, approval_id)
    if request is None:
        raise HTTPException(status_code=404, detail="Product approval request not found")
    path = Path(request.source_image_path).resolve()
    uploads_root = settings.uploads_dir.resolve()
    media_root = settings.media_dir.resolve()
    if not path.is_file() or (uploads_root not in path.parents and media_root not in path.parents):
        raise HTTPException(status_code=404, detail="Original product photo is unavailable")
    return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "image/jpeg")


@router.post("/product-approvals/{approval_id}/confirm")
async def confirm_product_approval(
    approval_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_superadmin),
):
    request = await db.scalar(select(ProductCreationRequest).where(
        ProductCreationRequest.id == approval_id
    ).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Product approval request not found")
    if request.status != "pending":
        raise HTTPException(status_code=409, detail=f"This request has already been {request.status}.")
    moderator = await db.get(User, request.moderator_user_id)
    conversation = await db.scalar(select(Conversation).where(
        Conversation.id == request.conversation_id
    ).with_for_update())
    if moderator is None or conversation is None:
        raise HTTPException(status_code=409, detail="The requesting user or chat conversation is no longer available")

    try:
        # The decision, new Product, moderator chat message and moderator
        # notification are committed together. This prevents duplicate product
        # creation if two superadmins click Confirm at nearly the same time.
        await db.execute(text("SELECT set_config('app.suppress_product_notifications', 'on', true)"))
        product = await create_draft_product(
            db,
            name=request.product_name,
            description=request.description,
            source_image=Path(request.source_image_path),
            generated=request.generated_images or [],
            actor_role="admin",
            price=request.price,
            quantity=request.quantity,
            color_name=request.color_name,
            color_hex=request.color_hex,
            currency=request.currency,
            actor_user_id=str(actor.id),
            commit=False,
        )
    except (ValueError, PermissionError, OSError) as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=f"The product could not be created: {exc}") from exc

    reviewer_name = _approval_reviewer_name(actor)
    moderator_message_text = (
        f"Admin {reviewer_name} has accepted your request. The product is now in the database."
    )
    request.status = "approved"
    request.reviewer_user_id = actor.id
    request.product_id = product.id
    request.decided_at = datetime.now(timezone.utc)
    request.rejection_reason = None
    decision_message = ChatMessage(
        conversation_id=conversation.id, role="assistant", content=moderator_message_text,
        response_json={"type": "product_approval_decision", "approval_status": "approved",
                       "approval_id": str(request.id), "product_id": str(product.id)},
    )
    db.add(decision_message)
    db.add(AdminNotification(
        recipient_user_id=moderator.id,
        event_type="product.approval_approved",
        title="Your product creation request was approved",
        message=moderator_message_text,
        resource_type="product_approval", resource_id=request.id,
        payload={"approval_id": str(request.id), "product_id": str(product.id),
                 "conversation_id": str(conversation.id), "admin_name": reviewer_name,
                 "chat_message": moderator_message_text},
    ))
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await index_product_images(product)
    await db.refresh(request)
    return {"status": "approved", "approval_id": str(request.id),
            "product": serialize_product(product), "chat_message": moderator_message_text}


@router.post("/product-approvals/{approval_id}/decline")
async def decline_product_approval(
    approval_id: UUID,
    payload: ProductApprovalDecline,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_superadmin),
):
    request = await db.scalar(select(ProductCreationRequest).where(
        ProductCreationRequest.id == approval_id
    ).with_for_update())
    if request is None:
        raise HTTPException(status_code=404, detail="Product approval request not found")
    if request.status != "pending":
        raise HTTPException(status_code=409, detail=f"This request has already been {request.status}.")
    moderator = await db.get(User, request.moderator_user_id)
    conversation = await db.scalar(select(Conversation).where(
        Conversation.id == request.conversation_id
    ).with_for_update())
    if moderator is None or conversation is None:
        raise HTTPException(status_code=409, detail="The requesting user or chat conversation is no longer available")

    reason = (payload.reason or "").strip() or "[Not Applicable]"
    reviewer_name = _approval_reviewer_name(actor)
    moderator_message_text = (
        f"Admin {reviewer_name} has refused your request. Reason: {reason}"
    )
    request.status = "rejected"
    request.reviewer_user_id = actor.id
    request.rejection_reason = reason
    request.decided_at = datetime.now(timezone.utc)
    db.add(ChatMessage(
        conversation_id=conversation.id, role="assistant", content=moderator_message_text,
        response_json={"type": "product_approval_decision", "approval_status": "rejected",
                       "approval_id": str(request.id), "reason": reason},
    ))
    db.add(AdminNotification(
        recipient_user_id=moderator.id,
        event_type="product.approval_rejected",
        title="Your product creation request was declined",
        message=moderator_message_text,
        resource_type="product_approval", resource_id=request.id,
        payload={"approval_id": str(request.id), "conversation_id": str(conversation.id),
                 "admin_name": reviewer_name, "reason": reason,
                 "chat_message": moderator_message_text},
    ))
    await db.commit()
    return {"status": "rejected", "approval_id": str(request.id),
            "reason": reason, "chat_message": moderator_message_text}


@router.get("/users", response_model=list[UserView])
async def list_users(
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev")),
):
    users = (await db.scalars(select(User).order_by(User.created_at.desc()))).all()
    return [UserView(id=str(user.id), email=user.email, phone=user.phone, role=user.role, is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active), created_at=user.created_at) for user in users]


@router.get("/users/{user_id}/review", response_model=UserView)
async def get_user_for_review(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_superadmin),
):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return UserView(
        id=str(user.id), email=user.email, phone=user.phone, role=user.role,
        is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active),
        created_at=user.created_at,
    )


@router.patch("/users/{user_id}/access", response_model=UserView)
async def update_user_access(
    user_id: UUID,
    payload: UserAccessUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_superadmin),
):
    # Serialize changes to the active superadmin set so concurrent requests
    # cannot remove the final active superadmin.
    active_superadmins = (await db.scalars(
        select(User).where(
            User.role == "admin", User.is_superadmin.is_(True), User.is_active.is_(True)
        ).order_by(User.id).with_for_update()
    )).all()
    target = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == actor.id and (not payload.is_active or payload.role != "admin" or not payload.is_superadmin):
        raise HTTPException(status_code=409, detail="You cannot deactivate or remove your own superadmin access.")
    if payload.is_superadmin and payload.role != "admin":
        raise HTTPException(status_code=422, detail="Only users with the Admin role can be superadmins.")

    desired_superadmin = bool(payload.is_superadmin) if payload.role == "admin" else False
    loses_active_superadmin = (
        bool(target.is_active) and target.role == "admin" and bool(target.is_superadmin)
        and not (payload.is_active and payload.role == "admin" and desired_superadmin)
    )
    if loses_active_superadmin and len(active_superadmins) <= 1:
        raise HTTPException(status_code=409, detail="At least one active superadmin account must remain configured.")

    target.role = payload.role
    target.is_active = payload.is_active
    target.is_superadmin = desired_superadmin
    if not target.is_active:
        account_session = await db.get(AccountSession, target.id, with_for_update=True)
        if account_session and account_session.revoked_at is None:
            account_session.revoked_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(target)
    return UserView(
        id=str(target.id), email=target.email, phone=target.phone, role=target.role,
        is_superadmin=bool(target.is_superadmin), is_active=bool(target.is_active),
        created_at=target.created_at,
    )


@router.patch("/users/{user_id}/role", response_model=UserView)
async def update_user_role(
    user_id: UUID,
    payload: UserRoleUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_admin_or_dev),
):
    # Lock privileged accounts in a stable order before checking the last-admin
    # invariant. This prevents two concurrent role changes from demoting the
    # final Admin/Dev accounts at the same time.
    privileged_users = (await db.scalars(
        select(User)
        .where(User.role.in_(["admin", "dev"]))
        .order_by(User.id)
        .with_for_update()
    )).all()

    user = await db.scalar(
        select(User).where(User.id == user_id).with_for_update()
    )
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_superadmin and payload.role != "admin":
        raise HTTPException(status_code=409, detail="A superadmin account must remain an Admin until its superadmin flag is removed.")

    if user.role in {"admin", "dev"} and payload.role not in {"admin", "dev"}:
        if len(privileged_users) <= 1:
            raise HTTPException(
                status_code=409,
                detail="At least one Admin or Dev account must remain in the system.",
            )

    user.role = payload.role
    await db.commit()
    await db.refresh(user)
    return UserView(id=str(user.id), email=user.email, phone=user.phone, role=user.role, is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active), created_at=user.created_at)


@router.patch("/users/{user_id}/superadmin", response_model=UserView)
async def update_user_superadmin(
    user_id: UUID,
    payload: UserSuperadminUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("dev")),
):
    # Lock the active superadmin set in a stable order so concurrent changes
    # cannot demote the final two superadmins at the same time.
    active_superadmins = (await db.scalars(
        select(User).where(User.role == "admin", User.is_superadmin.is_(True), User.is_active.is_(True))
        .order_by(User.id).with_for_update()
    )).all()
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.is_superadmin and user.role != "admin":
        raise HTTPException(status_code=422, detail="Only users with the Admin role can be superadmins.")
    if user.is_superadmin and not payload.is_superadmin and len(active_superadmins) <= 1:
        raise HTTPException(status_code=409, detail="At least one superadmin account must remain configured.")
    user.is_superadmin = payload.is_superadmin
    await db.commit()
    await db.refresh(user)
    return UserView(id=str(user.id), email=user.email, phone=user.phone, role=user.role, is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active), created_at=user.created_at)


@router.get("/dashboard")
async def dashboard_metrics(
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev", "moderator")),
):
    """Return catalog counts for Admin/Dev/Moderator dashboard sessions.

    User counts are added only for Admin and Dev accounts. `in_stock` and
    `sold_out` are derived from quantity, not the separate
    publication lifecycle field (`draft`, `active`, `inactive`). `new_products`
    means products created during the trailing 30 days, including drafts.
    """
    now = datetime.now(timezone.utc)
    period_start = now - timedelta(days=30)

    total_products = int(await db.scalar(select(func.count(Product.id)) ) or 0)
    in_stock = int(await db.scalar(
        select(func.count(Product.id)).where(Product.quantity > 0)
    ) or 0)
    sold_out = int(await db.scalar(
        select(func.count(Product.id)).where(Product.quantity == 0)
    ) or 0)
    new_products = int(await db.scalar(
        select(func.count(Product.id)).where(Product.created_at >= period_start)
    ) or 0)

    # Current on-hand inventory value is price × remaining batch quantity.
    # Keep currencies grouped; never add EGP, USD, SAR, etc. into one amount.
    inventory_value_rows = (await db.execute(
        select(
            ProductProp.currency,
            func.sum(ProductProp.price * ProductProp.quantity),
        )
        .group_by(ProductProp.currency)
        .order_by(ProductProp.currency)
    )).all()
    inventory_value_by_currency = serialize_inventory_value_totals(inventory_value_rows)

    response = {
        "generated_at": now.isoformat(),
        "new_products_period_days": 30,
        "products": {
            "total": total_products,
            "new_last_30_days": new_products,
            "in_stock": in_stock,
            "sold_out": sold_out,
        },
        "inventory_value_by_currency": inventory_value_by_currency,
    }

    # Account totals and role distribution are sensitive admin information.
    # The service returns None for roles that must not receive this data.
    user_counts = await get_user_role_counts(db, actor.role)
    if user_counts is not None:
        response["users"] = user_counts
    return response


@router.get("/products")
async def admin_list_products(
    search: str | None = Query(default=None, max_length=160),
    stock_status: str | None = Query(default=None, pattern="^(in_stock|sold_out)$"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
):
    """Paginated product list with image, barcode and audit metadata."""
    conditions = []
    if search and search.strip():
        term = f"%{search.strip()}%"
        conditions.append(or_(
            Product.name.ilike(term),
            Product.brand.ilike(term),
            Product.sku.ilike(term),
            Product.description.ilike(term),
        ))
    if stock_status == "in_stock":
        conditions.append(Product.quantity > 0)
    elif stock_status == "sold_out":
        conditions.append(Product.quantity == 0)

    statement = select(Product).options(
        selectinload(Product.images), selectinload(Product.barcodes),
        selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
    )
    count_statement = select(func.count(Product.id))
    if conditions:
        statement = statement.where(*conditions)
        count_statement = count_statement.where(*conditions)

    ordered_statement = statement.order_by(Product.created_at.desc(), Product.id.desc()).offset(offset)
    if actor.role == "normal":
        # A read-only account may browse the catalog, but receives no aggregate
        # catalog counts or total-page metric from the admin API.
        rows = (await db.scalars(ordered_statement.limit(limit + 1))).all()
        has_more = len(rows) > limit
        rows = rows[:limit]
        total = None
    else:
        total = int(await db.scalar(count_statement) or 0)
        rows = (await db.scalars(ordered_statement.limit(limit))).all()
        has_more = offset + len(rows) < total

    return {
        "items": [serialize_product(item) for item in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
    }


def _merchant_slug(name: str) -> str:
    import re
    value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return value or f"merchant-{UUID(int=0).hex[:8]}"


@router.get("/merchants")
async def list_merchants(
    include_inactive: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_admin_or_dev),
):
    statement = select(Merchant).order_by(Merchant.is_system.asc(), Merchant.name.asc())
    if not include_inactive:
        statement = statement.where(Merchant.is_active.is_(True))
    rows = (await db.scalars(statement)).all()
    return {"items": [merchant_dict(item) for item in rows]}


@router.post("/merchants", status_code=201)
async def create_merchant(
    payload: MerchantCreate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_admin_or_dev),
):
    name = payload.name.strip()
    duplicate = await db.scalar(select(Merchant.id).where(func.lower(Merchant.name) == name.lower()))
    if duplicate:
        raise HTTPException(status_code=409, detail="A merchant with this name already exists.")
    base_slug = _merchant_slug(name)
    slug = base_slug
    suffix = 2
    while await db.scalar(select(Merchant.id).where(Merchant.slug == slug)) is not None:
        slug = f"{base_slug}-{suffix}"
        suffix += 1
    merchant = Merchant(
        name=name, slug=slug, merchant_type=payload.merchant_type, is_active=True,
        is_system=False, contact_name=payload.contact_name,
        contact_email=str(payload.contact_email) if payload.contact_email else None,
        contact_phone=payload.contact_phone, notes=payload.notes,
    )
    db.add(merchant)
    try:
        await db.commit()
        await db.refresh(merchant)
    except Exception:
        await db.rollback()
        raise
    return {"merchant": merchant_dict(merchant)}


@router.patch("/merchants/{merchant_id}")
async def update_merchant(
    merchant_id: UUID,
    payload: MerchantUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_admin_or_dev),
):
    merchant = await db.scalar(select(Merchant).where(Merchant.id == merchant_id).with_for_update())
    if merchant is None:
        raise HTTPException(status_code=404, detail="Merchant not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide a merchant field to update")
    if merchant.is_system and "name" in changes:
        raise HTTPException(status_code=409, detail="System merchants cannot be renamed.")
    if "name" in changes and changes["name"] is not None:
        new_name = changes["name"].strip()
        duplicate = await db.scalar(select(Merchant.id).where(
            func.lower(Merchant.name) == new_name.lower(), Merchant.id != merchant.id
        ))
        if duplicate:
            raise HTTPException(status_code=409, detail="A merchant with this name already exists.")
        merchant.name = new_name
        if not merchant.is_system:
            base_slug = _merchant_slug(new_name)
            slug = base_slug
            suffix = 2
            while await db.scalar(select(Merchant.id).where(Merchant.slug == slug, Merchant.id != merchant.id)) is not None:
                slug = f"{base_slug}-{suffix}"
                suffix += 1
            merchant.slug = slug
    for field in ("merchant_type", "is_active", "contact_name", "contact_email", "contact_phone", "notes"):
        if field in changes:
            setattr(merchant, field, changes[field])
    if merchant.is_system and merchant.slug == "legacy-unassigned":
        merchant.is_active = False
    await db.commit()
    await db.refresh(merchant)
    return {"merchant": merchant_dict(merchant)}


@router.get("/products/{product_id}/inventory")
async def product_inventory(
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
):
    product = await db.get(Product, product_id)
    if product is None: raise HTTPException(status_code=404, detail="Product not found")
    items = await list_product_inventory(db, product_id)
    return {"product_id": str(product_id), "total_quantity": int(product.quantity or 0), "items": items}


@router.get("/merchants/{merchant_id}/inventory")
async def merchant_inventory(
    merchant_id: UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_admin_or_dev),
):
    merchant = await db.get(Merchant, merchant_id)
    if merchant is None:
        raise HTTPException(status_code=404, detail="Merchant not found")
    rows = (await db.execute(
        select(ProductMerchantStock, Product, ProductProp)
        .join(Product, Product.id == ProductMerchantStock.product_id)
        .join(ProductProp, ProductProp.id == ProductMerchantStock.product_prop_id)
        .where(ProductMerchantStock.merchant_id == merchant_id)
        .order_by(Product.name.asc(), ProductProp.created_at.asc(), ProductProp.id.asc())
        .offset(offset).limit(limit)
    )).all()
    return {
        "merchant": merchant_dict(merchant),
        "items": [{"product_id": str(product.id), "product_prop_id": str(prop.id), "name": product.name, "sku": product.sku,
                   "brand": product.brand, "price": format(prop.price, ".2f"), "currency": prop.currency,
                   "color_name": prop.color_name, "color_hex": prop.color_hex,
                   "batch_created_at": prop.created_at.isoformat() if prop.created_at else None,
                   "product_quantity": int(product.quantity or 0), "batch_quantity": int(prop.quantity or 0),
                   "merchant_quantity": int(stock.quantity)}
                  for stock, product, prop in rows],
        "limit": limit, "offset": offset,
    }


def _safe_managed_file(raw_path: str, root: Path) -> Path:
    """Resolve a DB-managed path and fail closed outside its storage root."""
    resolved_root = root.resolve()
    resolved_path = Path(raw_path).resolve()
    if resolved_root not in resolved_path.parents or not resolved_path.is_file():
        raise HTTPException(status_code=404, detail="Product file not found")
    return resolved_path


@router.get("/products/{product_id}/images/{image_id}/download")
async def download_product_image(
    product_id: UUID,
    image_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
):
    image = await db.scalar(select(ProductImage).where(
        ProductImage.id == image_id,
        ProductImage.product_id == product_id,
    ))
    if image is None:
        raise HTTPException(status_code=404, detail="Product image not found")
    path = _safe_managed_file(image.image_path, settings.media_dir)
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type, filename=path.name)


@router.get("/products/{product_id}/barcode/preview")
async def preview_product_barcode(
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
):
    barcode = await db.scalar(select(ProductBarcode).where(
        ProductBarcode.product_id == product_id,
        ProductBarcode.is_primary.is_(True),
    ))
    if barcode is None:
        raise HTTPException(status_code=404, detail="Product barcode not found")
    path = None
    if barcode.file_path:
        try:
            path = _safe_managed_file(barcode.file_path, settings.barcodes_dir)
        except HTTPException:
            path = None
    if path is None:
        path = write_code128_svg(barcode.value, str(product_id))
    return Response(content=path.read_text(encoding="utf-8"), media_type="image/svg+xml")


@router.get("/products/{product_id}/barcode/download")
async def download_product_barcode(
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev", "moderator", "normal")),
):
    barcode = await db.scalar(select(ProductBarcode).where(
        ProductBarcode.product_id == product_id,
        ProductBarcode.is_primary.is_(True),
    ))
    if barcode is None:
        raise HTTPException(status_code=404, detail="Product barcode not found")

    # External barcodes may not have a stored SVG. Render the stored identifier
    # as a Code 128 download in that case; the displayed barcode value remains
    # the exact database value. Never trust a path supplied by the browser.
    path = None
    if barcode.file_path:
        try:
            path = _safe_managed_file(barcode.file_path, settings.barcodes_dir)
        except HTTPException:
            path = None
    if path is None:
        path = write_code128_svg(barcode.value, str(product_id))
    return FileResponse(
        path,
        media_type="image/svg+xml",
        filename=f"barcode-{barcode.value}.svg",
    )


@router.get("/reports/{report_id}/download/{file_format}")
async def download_activity_report(
    report_id: UUID,
    file_format: str,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_admin_or_dev),
):
    """Download one of the report artifacts belonging to the current Admin/Dev."""
    field_by_format = {
        "pdf": ("pdf_path", "application/pdf", "catalogai-product-activity.pdf"),
        "xlsx": ("xlsx_path", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "catalogai-product-activity.xlsx"),
        "png": ("chart_path", "image/png", "catalogai-product-activity-chart.png"),
    }
    selected = field_by_format.get(file_format.lower())
    if selected is None:
        raise HTTPException(status_code=404, detail="Unsupported report format")
    report = await db.scalar(select(GeneratedReport).where(
        GeneratedReport.id == report_id,
        GeneratedReport.owner_user_id == actor.id,
    ))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    field_name, media_type, filename = selected
    raw_path = getattr(report, field_name)
    path = Path(raw_path).resolve()
    reports_root = settings.reports_dir.resolve()
    if reports_root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Report artifact is no longer available")
    return FileResponse(path, media_type=media_type, filename=filename)


# Notifications are persisted per recipient in PostgreSQL. PostgreSQL NOTIFY
# carries a compact recipient hint; the WebSocket fetches the authorized payload
# from this table so delivery works across workers and replicas.
def _notification_dict(item: AdminNotification) -> dict:
    return {
        "id": str(item.id),
        "event_type": item.event_type,
        "title": item.title,
        "message": item.message,
        "resource_type": item.resource_type,
        "resource_id": str(item.resource_id) if item.resource_id else None,
        "payload": item.payload or {},
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "read_at": item.read_at.isoformat() if item.read_at else None,
    }


@router.get("/notifications")
async def list_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    rows = (await db.scalars(
        select(AdminNotification)
        .where(AdminNotification.recipient_user_id == actor.id)
        .order_by(AdminNotification.created_at.desc(), AdminNotification.id.desc())
        .limit(limit)
    )).all()
    unread_count = int(await db.scalar(
        select(func.count(AdminNotification.id)).where(
            AdminNotification.recipient_user_id == actor.id,
            AdminNotification.read_at.is_(None),
        )
    ) or 0)
    # The cursor is always returned, including an empty inbox, to close the
    # race between loading the inbox and opening its WebSocket connection.
    cursor_row = rows[0] if rows else None
    cursor_time = cursor_row.created_at if cursor_row else datetime.now(timezone.utc)
    cursor_id = cursor_row.id if cursor_row else UUID(int=0)
    cursor = f"{cursor_time.isoformat()}|{cursor_id}"
    return {
        "items": [_notification_dict(item) for item in rows],
        "unread_count": unread_count,
        "cursor": cursor,
    }


@router.patch("/notifications/{notification_id}/read")
async def mark_notification_read(
    notification_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    item = await db.scalar(select(AdminNotification).where(
        AdminNotification.id == notification_id,
        AdminNotification.recipient_user_id == actor.id,
    ))
    if item is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    if item.read_at is None:
        item.read_at = datetime.now(timezone.utc)
        await db.commit()
    return {"notification": _notification_dict(item)}


@router.post("/notifications/read-all")
async def mark_all_notifications_read(
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    await db.execute(
        update(AdminNotification)
        .where(
            AdminNotification.recipient_user_id == actor.id,
            AdminNotification.read_at.is_(None),
        )
        .values(read_at=datetime.now(timezone.utc))
    )
    await db.commit()
    return {"status": "ok"}


def _parse_notification_cursor(raw: str | None) -> tuple[datetime, UUID]:
    if not raw:
        return datetime.now(timezone.utc) - timedelta(days=1), UUID(int=0)
    try:
        timestamp, notification_id = raw.rsplit("|", 1)
        parsed_time = datetime.fromisoformat(timestamp)
        if parsed_time.tzinfo is None:
            parsed_time = parsed_time.replace(tzinfo=timezone.utc)
        return parsed_time, UUID(notification_id)
    except (ValueError, TypeError):
        return datetime.now(timezone.utc), UUID(int=0)


@router.websocket("/notifications/ws")
@realtime_router.websocket("/ws")
async def notifications_websocket(websocket: WebSocket, since: str | None = None):
    """Authenticated realtime RPC and push channel for dashboard + chat metadata.

    The socket carries actual dashboard/user/notification/conversation data.
    PostgreSQL NOTIFY events push committed changes; there is no periodic data
    polling and no client HTTP GET round-trip after a WebSocket event.
    """
    origin = websocket.headers.get("origin")
    print(f'{origin=}')
    print(f'{[item.rstrip("/") for item in settings.origins]}')
    # if origin and origin.rstrip("/") not in {item.rstrip("/") for item in settings.origins}:
    #     await websocket.close(code=4403)
    #     return

    token = websocket.cookies.get("aiw_session")
    if not token:
        await websocket.close(code=4401)
        return
    try:
        claims = decode_access_claims(token)
        user_id = UUID(claims["sub"])
        session_id = str(claims.get("jti"))
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
        await websocket.close(code=4401)
        return

    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
        account_session = await db.get(AccountSession, user_id)
        if (
            user is None or not bool(user.is_active) or account_session is None
            or account_session.revoked_at is not None
            or str(account_session.session_id) != session_id
            or account_session.expires_at <= datetime.now(timezone.utc)
            or user.role not in {"admin", "dev", "moderator", "normal"}
        ):
            await websocket.close(code=4401)
            return
        recipient_role = user.role

    cursor_time, cursor_id = _parse_notification_cursor(since)
    dashboard_events: asyncio.Queue[dict] = asyncio.Queue(maxsize=250)
    event_subscription = None
    receive_task: asyncio.Task | None = None
    event_task: asyncio.Task | None = None
    try:
        event_subscription = await subscribe_dashboard_events(dashboard_events)
    except Exception:
        await websocket.close(code=1013)
        return

    async def send_command_error(command_id: str | None, message: str) -> None:
        await websocket.send_json({
            "type": "command_error", "command_id": command_id, "message": message,
        })

    async def execute_command(payload: dict) -> None:
        nonlocal cursor_time, cursor_id, recipient_role
        command_id = str(payload.get("command_id", ""))[:100]
        command_type = str(payload.get("type", ""))
        try:
            async with AsyncSessionLocal() as db:
                actor = await db.get(User, user_id)
                account_session = await db.get(AccountSession, user_id)
                if (
                    actor is None or not bool(actor.is_active) or account_session is None
                    or account_session.revoked_at is not None
                    or str(account_session.session_id) != session_id
                    or account_session.expires_at <= datetime.now(timezone.utc)
                ):
                    await websocket.close(code=4401)
                    raise WebSocketDisconnect(code=4401)
                recipient_role = actor.role

                if command_type == "dashboard.snapshot":
                    if actor.role not in {"admin", "dev", "moderator"}:
                        raise HTTPException(status_code=403, detail="Dashboard access is restricted to Admin, Dev and Moderator accounts")
                    result = await dashboard_metrics(db, actor)
                elif command_type == "users.list":
                    if actor.role not in {"admin", "dev"}:
                        raise HTTPException(status_code=403, detail="Users directory is restricted to Admin and Dev accounts")
                    result = await list_users(db, actor)
                elif command_type == "notifications.list":
                    result = await list_notifications(
                        limit=max(1, min(int(payload.get("limit", 50)), 100)), db=db, actor=actor
                    )
                    cursor_time, cursor_id = _parse_notification_cursor(result.get("cursor"))
                elif command_type == "notifications.mark_read":
                    notification_id = UUID(str(payload.get("notification_id", "")))
                    result = await mark_notification_read(notification_id, db=db, actor=actor)
                elif command_type == "notifications.read_all":
                    result = await mark_all_notifications_read(db=db, actor=actor)
                    unread_remaining = int(await db.scalar(
                        select(func.count(AdminNotification.id)).where(
                            AdminNotification.recipient_user_id == actor.id,
                            AdminNotification.read_at.is_(None),
                        )
                    ) or 0)
                    result = {"status": "ok", "unread_count": unread_remaining}
                elif command_type.startswith(("products.", "merchants.", "users.", "product_approval.")):
                    # Administrative/catalog reads and JSON mutations use the
                    # authenticated WebSocket RPC channel. Binary uploads and
                    # downloads intentionally remain HTTP streams.
                    from app.api import products as products_api
                    from app.schemas.auth import (
                        MerchantCreate, MerchantUpdate, ProductApprovalDecline,
                        ProductCreate, ProductPropCreate, ProductPropUpdate,
                        ProductStockReceive, ProductUpdate, UserAccessUpdate,
                        UserSuperadminUpdate,
                    )

                    def require_admin_superadmin() -> None:
                        if actor.role != "admin" or not bool(actor.is_superadmin):
                            raise HTTPException(status_code=403, detail="Only Admin superadmins can perform this action")

                    def require_admin_dev() -> None:
                        if actor.role not in {"admin", "dev"}:
                            raise HTTPException(status_code=403, detail="This operation is restricted to Admin and Dev accounts")

                    def require_product_editor_ws() -> None:
                        if actor.role not in {"admin", "dev", "moderator"}:
                            raise HTTPException(status_code=403, detail="Your account cannot edit products")

                    if command_type == "products.list":
                        result = await admin_list_products(
                            search=str(payload.get("search") or "") or None,
                            stock_status=str(payload.get("stock_status") or "") or None,
                            limit=max(1, min(int(payload.get("limit", 25)), 100)),
                            offset=max(0, int(payload.get("offset", 0))), db=db, actor=actor,
                        )
                    elif command_type == "products.inventory":
                        product_id = UUID(str(payload.get("product_id", "")))
                        result = await product_inventory(product_id, db=db, actor=actor)
                    elif command_type == "products.create":
                        require_product_editor_ws()
                        model = ProductCreate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id"}})
                        result = await products_api.create_product(model, db=db, user=actor)
                    elif command_type == "products.update":
                        require_product_editor_ws()
                        product_id = str(payload.get("product_id", ""))
                        model = ProductUpdate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "product_id"}})
                        result = await products_api.update_product(product_id, model, db=db, user=actor)
                    elif command_type == "products.delete":
                        require_admin_dev()
                        product_id = str(UUID(str(payload.get("product_id", ""))))
                        await products_api.delete_product(product_id, db=db, user=actor)
                        result = {"status": "deleted", "product_id": product_id}
                    elif command_type == "products.receive_stock":
                        require_admin_dev()
                        product_id = UUID(str(payload.get("product_id", "")))
                        model = ProductStockReceive.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "product_id"}})
                        result = await products_api.receive_product_stock(product_id, model, db=db, user=actor)
                    elif command_type == "products.create_batch":
                        require_product_editor_ws()
                        product_id = UUID(str(payload.get("product_id", "")))
                        model = ProductPropCreate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "product_id"}})
                        result = await products_api.add_product_prop(product_id, model, db=db, user=actor)
                    elif command_type == "products.update_batch":
                        require_product_editor_ws()
                        product_id = UUID(str(payload.get("product_id", "")))
                        prop_id = UUID(str(payload.get("product_prop_id", "")))
                        model = ProductPropUpdate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "product_id", "product_prop_id"}})
                        result = await products_api.edit_product_prop(product_id, prop_id, model, db=db, user=actor)
                    elif command_type == "merchants.list":
                        require_admin_dev()
                        result = await list_merchants(
                            include_inactive=bool(payload.get("include_inactive", False)), db=db, actor=actor
                        )
                    elif command_type == "merchants.create":
                        require_admin_dev()
                        model = MerchantCreate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id"}})
                        result = await create_merchant(model, db=db, actor=actor)
                    elif command_type == "merchants.update":
                        require_admin_dev()
                        merchant_id = UUID(str(payload.get("merchant_id", "")))
                        model = MerchantUpdate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "merchant_id"}})
                        result = await update_merchant(merchant_id, model, db=db, actor=actor)
                    elif command_type == "merchants.inventory":
                        require_admin_dev()
                        merchant_id = UUID(str(payload.get("merchant_id", "")))
                        result = await merchant_inventory(
                            merchant_id, limit=max(1, min(int(payload.get("limit", 50)), 200)),
                            offset=max(0, int(payload.get("offset", 0))), db=db, actor=actor,
                        )
                    elif command_type == "users.get_for_review":
                        require_admin_superadmin()
                        user_id_value = UUID(str(payload.get("user_id", "")))
                        result = await get_user_for_review(user_id_value, db=db, actor=actor)
                    elif command_type == "users.update_access":
                        require_admin_superadmin()
                        user_id_value = UUID(str(payload.get("user_id", "")))
                        model = UserAccessUpdate.model_validate({key: value for key, value in payload.items() if key not in {"type", "command_id", "user_id"}})
                        result = await update_user_access(user_id_value, model, db=db, actor=actor)
                    elif command_type == "users.update_role":
                        require_admin_dev()
                        from app.schemas.auth import UserRoleUpdate
                        user_id_value = UUID(str(payload.get("user_id", "")))
                        model = UserRoleUpdate.model_validate({"role": payload.get("role")})
                        result = await update_user_role(user_id_value, model, db=db, actor=actor)
                    elif command_type == "users.update_superadmin":
                        if actor.role != "dev":
                            raise HTTPException(status_code=403, detail="Only Dev accounts may change the superadmin flag")
                        user_id_value = UUID(str(payload.get("user_id", "")))
                        model = UserSuperadminUpdate.model_validate({"is_superadmin": payload.get("is_superadmin", False)})
                        result = await update_user_superadmin(user_id_value, model, db=db, actor=actor)
                    elif command_type == "product_approval.get":
                        require_admin_superadmin()
                        approval_id = UUID(str(payload.get("approval_id", "")))
                        result = await get_product_approval(approval_id, db=db, actor=actor)
                    elif command_type == "product_approval.confirm":
                        require_admin_superadmin()
                        approval_id = UUID(str(payload.get("approval_id", "")))
                        result = await confirm_product_approval(approval_id, db=db, actor=actor)
                    elif command_type == "product_approval.decline":
                        require_admin_superadmin()
                        approval_id = UUID(str(payload.get("approval_id", "")))
                        model = ProductApprovalDecline.model_validate({"reason": payload.get("reason")})
                        result = await decline_product_approval(approval_id, model, db=db, actor=actor)
                    else:
                        raise HTTPException(status_code=422, detail="Unsupported administrative realtime command")
                elif command_type.startswith("memory."):
                    # Personal memory settings and memory retrieval are small
                    # request/response operations and use the same authenticated
                    # realtime command channel as the chat workspace.
                    from app.api import memory as memory_api
                    from app.schemas.auth import MemorySettingsPatch

                    if command_type == "memory.settings.get":
                        result = await memory_api.get_memory_settings(db=db, user=actor)
                    elif command_type == "memory.settings.update":
                        model = MemorySettingsPatch.model_validate({"enabled": payload.get("enabled", False)})
                        result = await memory_api.patch_memory_settings(model, db=db, user=actor)
                    elif command_type == "memory.list":
                        result = await memory_api.list_memories(request=websocket, user=actor)
                    elif command_type == "memory.delete":
                        await memory_api.delete_memory(str(payload.get("memory_id", "")), request=websocket, user=actor)
                        result = {"status": "deleted"}
                    elif command_type == "memory.clear":
                        await memory_api.clear_memories(request=websocket, user=actor)
                        result = {"status": "cleared"}
                    else:
                        raise HTTPException(status_code=422, detail="Unsupported memory realtime command")
                elif command_type.startswith("conversation."):
                    # Conversation list/detail/create/delete and text-only AI
                    # turns are RPC commands on this socket. Image/file payloads
                    # remain multipart HTTP uploads to avoid base64 expansion.
                    from app.api import chat as chat_api

                    if command_type == "conversation.list":
                        result = await chat_api.list_conversations(
                            limit=max(1, min(int(payload.get("limit", 50)), 100)), db=db, user=actor
                        )
                    elif command_type == "conversation.get":
                        conversation_id = UUID(str(payload.get("conversation_id", "")))
                        result = await chat_api.get_conversation(conversation_id, db=db, user=actor)
                    elif command_type == "conversation.create":
                        result = await chat_api.create_conversation(
                            {"title": str(payload.get("title") or "New conversation")}, db=db, user=actor
                        )
                    elif command_type == "conversation.delete":
                        conversation_id = UUID(str(payload.get("conversation_id", "")))
                        result = await chat_api.delete_conversation(
                            conversation_id, request=websocket, db=db, user=actor
                        )
                    elif command_type == "conversation.send_text":
                        conversation_id = UUID(str(payload.get("conversation_id", "")))
                        raw_message = payload.get("message", "")
                        if not isinstance(raw_message, str):
                            raise HTTPException(status_code=422, detail="Message must be text")
                        barcode = payload.get("barcode")
                        if barcode is not None and not isinstance(barcode, str):
                            raise HTTPException(status_code=422, detail="Barcode must be text")
                        message_id_raw = payload.get("message_id")
                        message_id = UUID(str(message_id_raw)) if message_id_raw else None
                        mode = str(payload.get("mode", "image"))
                        result = await chat_api.send_message(
                            conversation_id, websocket, raw_message, mode, barcode,
                            None, message_id, db, actor,
                        )
                    elif command_type == "dev_assistant.command":
                        if actor.role != "dev":
                            raise HTTPException(status_code=403, detail="The Dev assistant is available only to Dev accounts")
                        from app.api.dev_assistant import DevAssistantCommand, execute_voice_command
                        raw_command = payload.get("command", "")
                        language = payload.get("language", "ar")
                        if not isinstance(raw_command, str) or language not in {"ar", "en"}:
                            raise HTTPException(status_code=422, detail="Invalid Dev assistant command")
                        conversation_raw = payload.get("conversation_id")
                        request_model = DevAssistantCommand(
                            command=raw_command, language=language,
                            conversation_id=UUID(str(conversation_raw)) if conversation_raw else None,
                        )
                        result = await execute_voice_command(request_model, db=db, user=actor)
                    else:
                        raise HTTPException(status_code=422, detail="Unsupported conversation command")
                else:
                    raise HTTPException(status_code=422, detail="Unsupported realtime command")

            await websocket.send_json({
                "type": "command_result", "command_id": command_id,
                "result": jsonable_encoder(result),
            })
        except WebSocketDisconnect:
            raise
        except HTTPException as exc:
            if exc.status_code == 401:
                await websocket.close(code=4401)
                raise WebSocketDisconnect(code=4401)
            await send_command_error(command_id, str(exc.detail))
        except (ValueError, TypeError) as exc:
            await send_command_error(command_id, f"Invalid command payload: {exc}")
        except Exception:
            logger.exception("Realtime WebSocket command failed: %s", command_type)
            await send_command_error(command_id, "The realtime command could not be completed")

    try:
        await websocket.accept()
        await websocket.send_json({"type": "ready", "protocol": "catalogai.realtime.v1"})
        receive_task = asyncio.create_task(
            websocket.receive_json(), name="catalogai-realtime-receive"
        )
        # Keep one queue waiter alive across RPC requests and heartbeat timeouts.
        # Recreating it on every loop iteration leaked pending Queue.get() tasks
        # whenever the browser sent a command before a dashboard event arrived.
        event_task = asyncio.create_task(
            dashboard_events.get(), name="catalogai-realtime-dashboard-event"
        )
        last_heartbeat = asyncio.get_running_loop().time()

        while True:
            done, _pending = await asyncio.wait(
                {receive_task, event_task}, timeout=25, return_when=asyncio.FIRST_COMPLETED
            )

            if receive_task in done:
                payload = receive_task.result()
                receive_task = asyncio.create_task(
                    websocket.receive_json(), name="catalogai-realtime-receive"
                )
                if isinstance(payload, dict):
                    await execute_command(payload)
                else:
                    await send_command_error(None, "Realtime commands must be JSON objects")

            pending_events: list[dict] = []
            if event_task in done:
                pending_events.append(event_task.result())
                while not dashboard_events.empty():
                    try:
                        pending_events.append(dashboard_events.get_nowait())
                    except asyncio.QueueEmpty:
                        break
                # Replace the completed queue waiter only after consuming it.
                event_task = asyncio.create_task(
                    dashboard_events.get(), name="catalogai-realtime-dashboard-event"
                )

            if pending_events:
                # A role change can affect both authorization and which data
                # the socket may continue to receive.
                if any(item.get("entity") == "users" for item in pending_events):
                    async with AsyncSessionLocal() as db:
                        current_user = await db.get(User, user_id)
                        current_session = await db.get(AccountSession, user_id)
                        if (
                            current_user is None or not bool(current_user.is_active)
                            or current_session is None or current_session.revoked_at is not None
                            or str(current_session.session_id) != session_id
                            or current_session.expires_at <= datetime.now(timezone.utc)
                        ):
                            await websocket.close(code=4401)
                            return
                        recipient_role = current_user.role

                recipient_events = [
                    item for item in pending_events
                    if item.get("audience") == "recipient"
                    and str(item.get("recipient_user_id")) == str(user_id)
                ]
                owner_events = [
                    item for item in pending_events
                    if item.get("audience") == "owner"
                    and str(item.get("owner_user_id")) == str(user_id)
                ]
                visible_dashboard_events = [
                    item for item in pending_events
                    if (
                        item.get("audience") == "dashboard"
                        and recipient_role in {"admin", "dev", "moderator"}
                    ) or (
                        item.get("audience") == "admins"
                        and recipient_role in {"admin", "dev"}
                    )
                ]

                for _event in recipient_events:
                    # The trigger carries only recipient identity and entity;
                    # notification body is fetched server-side for this user.
                    async with AsyncSessionLocal() as db:
                        statement = (
                            select(AdminNotification)
                            .where(
                                AdminNotification.recipient_user_id == user_id,
                                or_(
                                    AdminNotification.created_at > cursor_time,
                                    and_(AdminNotification.created_at == cursor_time,
                                         AdminNotification.id > cursor_id),
                                ),
                            )
                            .order_by(AdminNotification.created_at.asc(), AdminNotification.id.asc())
                            .limit(100)
                        )
                        new_notifications = (await db.scalars(statement)).all()
                        for item in new_notifications:
                            await websocket.send_json({
                                "type": "notification", "notification": _notification_dict(item),
                            })
                            cursor_time, cursor_id = item.created_at, item.id

                for item in owner_events:
                    await websocket.send_json({
                        "type": "conversation_changed",
                        "conversation_id": str(item.get("conversation_id", "")),
                        "operation": item.get("operation", "UPDATE"),
                    })

                if visible_dashboard_events:
                    async with AsyncSessionLocal() as db:
                        current_user = await db.get(User, user_id)
                        if current_user and current_user.role in {"admin", "dev", "moderator"}:
                            snapshot = await dashboard_metrics(db, current_user)
                            await websocket.send_json({
                                "type": "dashboard.snapshot", "metrics": jsonable_encoder(snapshot),
                                "generated_at": datetime.now(timezone.utc).isoformat(),
                            })
                            if (
                                current_user.role in {"admin", "dev"}
                                and any(item.get("entity") == "users" for item in visible_dashboard_events)
                            ):
                                users = await list_users(db, current_user)
                                await websocket.send_json({
                                    "type": "users.snapshot", "users": jsonable_encoder(users),
                                })
                    changed_entities = {str(item.get("entity")) for item in visible_dashboard_events}
                    if changed_entities.intersection({"products", "product_props", "product_merchant_stocks", "stock_movements", "product_images", "product_barcodes"}):
                        await websocket.send_json({
                            "type": "products.changed",
                            "entities": sorted(changed_entities),
                            "generated_at": datetime.now(timezone.utc).isoformat(),
                        })
                    if "merchants" in changed_entities:
                        await websocket.send_json({
                            "type": "merchants.changed",
                            "generated_at": datetime.now(timezone.utc).isoformat(),
                        })
                    if "product_creation_requests" in changed_entities and recipient_role == "admin":
                        async with AsyncSessionLocal() as db:
                            current_user = await db.get(User, user_id)
                            if current_user and bool(current_user.is_superadmin):
                                await websocket.send_json({
                                    "type": "product_approvals.changed",
                                    "generated_at": datetime.now(timezone.utc).isoformat(),
                                })
                    await websocket.send_json({
                        "type": "dashboard_changed",
                        "events": visible_dashboard_events[-25:],
                        "generated_at": datetime.now(timezone.utc).isoformat(),
                    })

            loop_time = asyncio.get_running_loop().time()
            if loop_time - last_heartbeat >= 25:
                await websocket.send_json({
                    "type": "heartbeat", "server_time": datetime.now(timezone.utc).isoformat(),
                })
                last_heartbeat = loop_time
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        # Always cancel and await both child tasks. This prevents orphaned
        # websocket receive operations and Queue.get() waiters on disconnect.
        child_tasks = [task for task in (receive_task, event_task) if task is not None]
        for task in child_tasks:
            if not task.done():
                task.cancel()
        if child_tasks:
            await asyncio.gather(*child_tasks, return_exceptions=True)
        if event_subscription is not None:
            try:
                await event_subscription.close()
            except Exception:
                pass

