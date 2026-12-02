"""Interpret create/update/sale commands from image or barcode chat turns.

The LLM only parses intent and values. It never writes SQL or decides whether
an operation is authorized; catalog services and role checks enforce writes.
"""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.ai.factory import get_chat_model
from app.core.config import settings
from app.services.product_command_rules import (
    extract_color_and_merchant, normalize_command_text, parse_explicit_product_command,
)
from app.services.unstock_command import is_sell_command_text

logger = logging.getLogger(__name__)


class ProductCommand(BaseModel):
    action: Literal["none", "create", "update", "sell"] = "none"
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    price_delta: Decimal | None = Field(default=None, max_digits=12, decimal_places=2)
    quantity: int | None = Field(default=None, ge=0, le=2_147_483_647)
    quantity_delta: int | None = Field(default=None, ge=-2_147_483_647, le=2_147_483_647)
    merchant_identifier: str | None = Field(default=None, max_length=180)
    color_name: str | None = Field(default=None, max_length=80)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    currency: str | None = None
    sale_quantity: int | None = Field(default=None, ge=0, le=2_147_483_647)
    sale_unit_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    lang: Literal["ar", "en"] = "en"
    product_prop_id: str | None = Field(default=None, max_length=64)
    create_new_batch: bool = False
    needs_clarification: bool = False
    clarification_message: str | None = None


_COMMAND_HINT = re.compile(
    r"\b(add|create|save|register|insert|update|change|set|modify|edit|"
    r"price|quantity|qty|stock|inventory|restock|re-stock|replenish|sell|sold|unstock|transfer|allocate)\b|"
    r"(أضف|اضف|إضافة|اضافة|أنشئ|انشئ|سجّل|سجل|احفظ|إحفظ|"
    r"حدّث|حدث|تعديل|عدّل|عدل|غيّر|غير|اجعل|اضبط|سعر|السعر|بيع|بع|بيعلي|بيعها|بيعهم|حول|حوّل|انقل|نقل|صرف|خصم|سحب|"
    r"كمية|الكمية|عدد|المخزون|مخزون|اعادة تخزين|إعادة تخزين|خزن|خزّن)",
    re.IGNORECASE,
)

# Do not invoke an intent-extraction LLM for read-only questions that merely
# mention a product field (for example, "what is the price?").
_COMMAND_ACTION_HINT = re.compile(
    r"\b(add|create|save|register|insert|update|change|set|modify|edit|"
    r"increase|decrease|raise|lower|adjust|restock|re-stock|replenish|stock|sell|sold|unstock|transfer|allocate)\b|"
    r"(أضف|اضف|إضافة|اضافة|أنشئ|انشئ|سجّل|سجل|احفظ|إحفظ|"
    r"حدّث|حدث|تعديل|عدّل|عدل|غيّر|غير|اجعل|اضبط|زود|زد|ارفع|خفض|قلل|بيع|بع|بيعلي|بيعها|بيعهم|حول|حوّل|انقل|نقل|صرف|خصم|سحب|"
    r"انقص|زيادة|تغيير|اعادة تخزين|إعادة تخزين|خزن|خزّن)",
    re.IGNORECASE,
)


def _explicit_new_batch_requested(message: str) -> bool:
    normalized = (message or "").casefold()
    return bool(re.search(
        r"\b(new batch|new lot|new receipt|separate batch|create a batch|new shipment|new delivery)\b|"
        r"دفعة جديدة|شحنة جديدة|توريد جديد|انشاء دفعة جديدة|إنشاء دفعة جديدة",
        normalized, re.I,
    ))


def _empty() -> dict:
    return {
        "action": "none",
        "price": None,
        "price_delta": None,
        "quantity": None,
        "quantity_delta": None,
        "merchant_identifier": None,
        "color_name": None,
        "color_hex": None,
        "currency": settings.product_currency.upper(),
        "currency_explicit": False,
        "product_prop_id": None,
        "create_new_batch": False,
    }


def _extract_json(text: str | dict | list) -> dict:
    """Extract one JSON object from common chat-model response shapes.

    Models sometimes wrap JSON in Markdown or add a short preamble. Try a
    normal JSON parse first, then scan for a balanced object. Never treat
    ordinary prose as a command.
    """
    if isinstance(text, dict):
        return text
    if isinstance(text, list):
        text = "\n".join(
            str(item.get("text", "")) if isinstance(item, dict) else str(item)
            for item in text
        )
    value = str(text or "").strip()
    if not value:
        raise ValueError("Product command parser returned an empty response")

    # First accept a pure JSON object (including whitespace around it).
    try:
        parsed = json.loads(value)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Then tolerate ```json fences and harmless explanatory text around JSON.
    decoder = json.JSONDecoder()
    for index, char in enumerate(value):
        if char != "{":
            continue
        try:
            parsed, _end = decoder.raw_decode(value[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("Product command parser did not return a JSON object")


def _command_fallback(
    message: str, *, pending_create: bool = False, sale_intent: bool = False
) -> dict:
    """Fail closed when the chat model is unavailable or returns unusable output."""
    result = _empty()
    if sale_intent:
        is_arabic = bool(re.search(r"[\u0600-\u06ff]", message or ""))
        result.update({
            "action": "sell",
            "lang": "ar" if is_arabic else "en",
            "needs_clarification": True,
            "clarification_message": (
                "مش قادر أحلل أمر البيع دلوقتي بسبب مشكلة في خدمة الذكاء الاصطناعي. "
                "مفيش أي بيع اتنفذ. جرّب تاني بعد شوية."
                if is_arabic else
                "The AI service could not interpret this sale request. Nothing was sold. Please try again shortly."
            ),
        })
        return result
    if pending_create:
        # The user is answering a staged product draft. Keep the draft intact
        # and ask for values again; never infer values from model prose.
        result["parse_error"] = True
        return result

    create_verb = re.search(
        r"\b(create|add|save|register|insert)\b|"
        r"(انشئ|انشاء|اضف|إضافة|اضافة|احفظ|سجل)", message, re.I,
    )
    update_verb = re.search(
        r"\b(update|change|modify|edit|set|adjust|increase|decrease|raise|lower|"
        r"restock|re-stock|replenish|stock)\b|"
        r"(حدّث|حدث|تعديل|عدّل|عدل|غيّر|غير|اجعل|اضبط|زود|زد|ارفع|خفض|قلل|"
        r"انقص|زيادة|تغيير|خزن|خزّن|اعادة تخزين|إعادة تخزين)",
        message, re.I,
    )
    if create_verb:
        result.update({
            "action": "create",
            "needs_clarification": True,
            "clarification_message": "لم أتمكن من قراءة تفاصيل طلب إنشاء المنتج بأمان. أعد إرسال السعر والكمية واللون بوضوح. لا حاجة لاختيار تاجر عند إنشاء المنتج؛ يمكنك تحديد جهة الاستلام لاحقاً عند تخصيص المخزون. لم يتم إنشاء أي سجل.",
        })
    elif update_verb:
        result.update({
            "action": "update",
            "needs_clarification": True,
            "clarification_message": "لم أتمكن من فهم التعديل بدقة. أعد كتابة الحقل والقيمة المطلوبة بوضوح. لم يتم إجراء أي تغيير.",
        })
    return result


def _normalize_currency(value: str | None) -> str:
    if not value:
        return settings.product_currency.upper()
    raw = value.strip().upper()
    if raw in {"EGP", "LE", "L.E", "جنيه", "جنيه مصري", "الجنيه المصري"}:
        return "EGP"
    if raw in {"USD", "$", "DOLLAR", "DOLLARS", "دولار", "الدولار"}:
        return "USD"
    if raw in {"EUR", "€", "EURO", "EUROS", "يورو"}:
        return "EUR"
    return raw


async def parse_product_command(message: str) -> dict:
    """Return normalized action/price/quantity, without performing any write."""
    message = (message or "").strip()
    print(f'[[parse_product_command]]:{message=}')
    if not message: return _empty()

    # Sale commands are interpreted by the configured chat model, just like
    # other natural-language product commands. Regex is used only to identify
    # a likely sale intent; it never extracts numbers, colors, or merchant names.
    sale_intent = is_sell_command_text(message)

    # Handle explicit numeric catalog commands deterministically before asking
    # a model to interpret them. In particular, distinguish a relative stock
    # change ("increase by 500") from an exact target ("set to 500") and a
    # comparison ("more than 500", which is not an exact value).
    explicit = None if sale_intent else parse_explicit_product_command(
        message, default_currency=settings.product_currency
    )
    print(f'{explicit=}')
    if explicit is not None:
        from app.services.product_command_rules import extract_color_and_merchant
        explicit.update({key: value for key, value in extract_color_and_merchant(message).items() if value is not None})
        normalized_message = message.casefold()
        explicit["create_new_batch"] = _explicit_new_batch_requested(message)
        if explicit.get("action") == "create":
            # Product creation records the opening quantity as unassigned. A
            # merchant is selected only in a later stock/receive operation.
            explicit["merchant_identifier"] = None
        explicit["currency_explicit"] = bool(
            re.search(r"\b(?:EGP|USD|EUR|GBP|SAR|AED|JOD|KWD|QAR|OMR|BHD|CAD|AUD|LE|L\.E)\b|[$€£]|جنيه|دولار|يورو|ريال|درهم", message, re.I)
        )
        prop_id_match = re.search(r"(?:batch|product_prop|دفعة)\s*(?:id|#|هو|:)?\s*([0-9a-fA-F]{8}-[0-9a-fA-F-]{27,})", message, re.I)
        if prop_id_match:
            explicit["product_prop_id"] = prop_id_match.group(1)
        price = explicit.get("price")
        if price is not None:
            explicit["price"] = format(Decimal(str(price)).quantize(Decimal("0.01")), ".2f")
        price_delta = explicit.get("price_delta")
        if price_delta is not None:
            explicit["price_delta"] = format(Decimal(str(price_delta)).quantize(Decimal("0.01")), ".2f")
        return explicit

    if not sale_intent and (not _COMMAND_HINT.search(message) or not _COMMAND_ACTION_HINT.search(message)):
        return _empty()

    system_prompt = """
أنت محلل أوامر كتالوج منتجات. مهمتك استخراج نية المستخدم والقيم فقط، ولا تنفذ أي عملية في قاعدة البيانات.

أعد كائن JSON فقط بالشكل التالي:
{
  "action": "none | create  | sell",
  "price": null,
  "price_delta": null,
  "quantity": null,
  "quantity_delta": null,
  "merchant_identifier": null,
  "color_name": null,
  "color_hex": null,
  "needs_clarification": false,
  "clarification_message": null,
  "currency": null,
  "sale_quantity": null,
  "sale_unit_price": null,
  "lang": "ar",
  "product_prop_id": null,
  "create_new_batch": false
}

القواعد:
- create فقط إذا طلب المستخدم صراحة إضافة/إنشاء/حفظ/تسجيل منتج جديد.
- update فقط إذا طلب المستخدم صراحة تعديل/تغيير/ضبط منتج موجود أو سعره أو كميته.
- none إذا كان يبحث أو يسأل عن السعر/الكمية دون طلب تغيير.
- استخرج السعر والكمية فقط إذا ذكرهما المستخدم صراحة. لا تستنتج أي قيمة من الصورة.
- السعر رقم عشري موجب أو صفر، والكمية عدد صحيح غير سالب. كل دفعة ProductProp لها سعر وكمية ولون وعملة منفصلة.
- العملة تكون رمزاً لكل ProductProp مثل EGP أو USD أو EUR. لا تقصر النظام على عملة واحدة.
- إذا لم يذكر المستخدم السعر أو الكمية، أعد null للحقل.
- لا تستخدم معلومات من رسائل سابقة لاستخراج قيم هذا الطلب.
- لا تخترع SKU أو اسم منتج أو سعراً أو كمية أو لوناً أو تاجراً.
- إذا ذكر المستخدم لون المنتج، املأ color_name وcolor_hex إن ذكر قيمة hex صراحة. إذا لم يذكر hex فاتركه null.
- لا تستخرج merchant_identifier ولا تطلب التاجر عند create أو عند إنشاء ProductProp من صورة؛ التاجر لا يُحدد إلا في أمر stock/restock صريح.
- عند stock/restock فقط، إذا ذكر المستخدم التاجر/المنصة التي ستستلم المخزون، املأ merchant_identifier بالاسم كما ورد، دون تخمين.
- لا تجعل create_new_batch=true لمجرد أن المستخدم ذكر السعر والكمية واللون. اجعله true فقط عندما يقول صراحة «دفعة جديدة / شحنة جديدة / new batch / new receipt». رفع صورة لمنتج موجود مع سعر وكمية ولون يُحوّل إلى دفعة جديدة آلياً في مسار الصورة.
- عند stock/restock: إذا ذكر المستخدم سعراً أو لوناً أو عملة محددة، فهذه محددات لاختيار ProductProp موجود مطابق، وليست طلباً لتعديل خصائص الدفعة. اترك product_prop_id=null؛ سيبحث النظام عن أقدم دفعة مطابقة. إذا لم توجد دفعة مطابقة، لا تُنشئ واحدة بصمت؛ اطلب منه قول «أنشئ دفعة جديدة» أو احذف المحددات لاستخدام FIFO.
- إذا لم يذكر المستخدم أي سعر/لون/عملة أو ProductProp ID عند إضافة كمية، اترك product_prop_id=null ليطبق النظام FIFO على أقدم دفعة.
- إذا حدد ProductProp ID، ضعه في product_prop_id لاستهداف تلك الدفعة بالذات.
- إذا قال المستخدم: "أضف هذا المنتج بسعر 520 جنيه وكمية 500"، فالإجراء create والسعر 520 والكمية 500 والعملة EGP.
- إذا قال المستخدم: "حدّث كمية المنتج إلى 20 فقط"، فالإجراء update والكمية 20 والسعر null.
- إذا قال المستخدم: "زِد الكمية بمقدار 500"، فالإجراء update وquantity_delta=500 ولا تضع quantity=500.
- إذا قال المستخدم: "restock this product with 50" أو "replenish stock by 50"، فالإجراء update وquantity_delta=50؛ الإضافة تكون إلى المخزون الحالي.
- إذا قال المستخدم: "mark this product as in stock" دون تحديد عدد وحدات، فاطلب عدد الوحدات ولا تفترض 1 أو أي قيمة أخرى.
- تنفيذ إعادة التخزين وتغيير الكمية مسموح فقط لـ Admin وDev.
- إذا قال المستخدم: "increase price with 50" أو "increase price by 50"، فالإجراء update وprice_delta=50.00 ولا تضع price=50.00.
- إذا قال المستخدم: "decrease price by 25.50"، فالإجراء update وprice_delta=-25.50.
- إذا قال المستخدم: "set price to 500"، فالإجراء update وprice=500 وprice_delta=null.
- إذا تضمن أمر المخزون سعراً دقيقاً ولوناً، فاعتبرهما محددات لدفعة موجودة، ولا تحدّث السعر أو اللون.
- لا تستنتج تغييراً نسبياً من علامة النسبة المئوية؛ اطلب توضيحاً إذا كانت العملية نسبة مئوية.
- إذا قال المستخدم: "اجعل الكمية أكثر من 500"، فلا تفترض أن القيمة 500؛ أعد needs_clarification=true واطلب القيمة النهائية الدقيقة.
- إذا قال المستخدم: "كم سعر المنتج؟"، فالإجراء none.
- sell فقط عندما يطلب المستخدم صراحة بيع/سحب/خصم وحدات من مخزون المنتج إلى تاجر أو منصة. لا تعتبر سؤالاً عن سعر البيع أمراً للبيع.
- في sell استخرج sale_quantity كعدد صحيح موجب فقط إذا ذكر المستخدم الكمية صراحة، وsale_unit_price كسعر الوحدة فقط إذا ذكره صراحة. لا تخلط بين رقم السعر ورقم الكمية مهما اختلف ترتيب الكلمات أو كانت الرسالة بالعربية أو اللهجة المصرية.
- في sell املأ merchant_identifier باسم التاجر/المنصة كما ذكره المستخدم، وcolor_name فقط إذا ذكر لوناً فعلياً، وcolor_hex فقط عند ذكر HEX صراحة. لا تعتبر كلمات مثل "الكمية" أو "السعر" أو "لون" أسماء ألوان أو تجار.
- في sell لا تضع السعر أو الكمية في حقول price/quantity العامة؛ استخدم sale_unit_price وsale_quantity فقط. اترك القيم غير المذكورة null ولا تستنتجها من الصورة أو سجل المنتج.
- إذا كان التاجر غائباً أو كانت الكمية/السعر ملتبسة أو تعارضت عدة قيم، اجعل needs_clarification=true واشرح المطلوب بلغة المستخدم. لا تنفذ البيع.
- إذا لم تُذكر عملة مع سعر البيع، اترك currency=null ليستخدم النظام عملة المنتج الافتراضية. إذا ذكرت، أعد رمز ISO من ثلاثة أحرف.
- أعد lang="ar" إذا كانت رسالة المستخدم بالعربية، وإلا lang="en".
- أمثلة بيع صحيحة:
  * "بيع ل (Noon) 1030 السعر 5 الكمية" => action=sell, merchant_identifier="Noon", sale_quantity=5, sale_unit_price=1030, color_name=null.
  * "بيع ل (Noon) 5 الكمية 1030 السعر" => نفس القيم السابقة.
  * "بيع 5 قطع لنون بسعر 1030 جنيه" => action=sell, merchant_identifier="نون", sale_quantity=5, sale_unit_price=1030, currency="EGP".
  * "sell 5 units to Noon at 1030 EGP each" => action=sell, merchant_identifier="Noon", sale_quantity=5, sale_unit_price=1030, currency="EGP".
""".strip()

    # The command parser is deliberately separate from the vision JSON-mode
    # provider. It can be backed by different OpenAI-compatible chat models,
    # some of which ignore JSON-only prompting. Retry once with an explicit
    # correction, then fail closed instead of raising through the chat graph.
    pending_create = message.casefold().startswith((
        "create this pending product using only these values:",
        "create a product from the uploaded image using only these values:",
    ))
    structured_response = False
    try:
        model = get_chat_model()
        provider = settings.chat_provider.strip().lower()
        model_id = settings.chat_model.strip().lower()

        # Groq documents JSON Object Mode for its GPT-OSS 20B/120B deployments.
        # Bind it only to this extraction call, never to ordinary chat/agent calls.
        bind_model = getattr(model, "bind", None)
        if (
            callable(bind_model)
            and provider == "groq"
            and model_id in {"openai/gpt-oss-120b", "openai/gpt-oss-20b"}
        ):
            model = bind_model(response_format={"type": "json_object"})

        # Cloudflare documents function calling for @cf/openai/gpt-oss-20b,
        # but its published JSON Mode support list does not include GPT-OSS.
        # Use the model's function-calling interface for typed extraction rather
        # than sending an unsupported response_format to Workers AI.
        elif (
            provider == "cloudflare"
            and model_id in {"@cf/openai/gpt-oss-20b", "@cf/openai/gpt-oss-120b"}
        ):
            structured_factory = getattr(model, "with_structured_output", None)
            if not callable(structured_factory):
                raise RuntimeError(
                    "The configured Cloudflare GPT-OSS chat model does not expose structured function calling"
                )
            model = structured_factory(ProductCommand, method="function_calling")
            structured_response = True
    except Exception:
        logger.warning(
            "Product command model is unavailable (provider=%s model=%s); no mutation will be attempted",
            settings.chat_provider, settings.chat_model, exc_info=True,
        )
        return _command_fallback(
            message, pending_create=pending_create, sale_intent=sale_intent
        )
    messages = [
        ("system", system_prompt + "\n\nCRITICAL: Return exactly one valid JSON object. No Markdown, no explanation, no text before or after the object."),
        ("human", message[:8000]),
    ]
    parsed = None
    parse_failure: Exception | None = None
    for attempt in range(2):
        response = None
        try:
            response = await model.ainvoke(messages)
            if structured_response and isinstance(response, ProductCommand):
                parsed = response
                break
            if structured_response and isinstance(response, dict):
                parsed = ProductCommand.model_validate(response)
                break
            content = getattr(response, "content", None)
            if content is None:
                content = getattr(response, "additional_kwargs", {}).get("parsed")
            parsed_payload = _extract_json(content)
            parsed = ProductCommand.model_validate(parsed_payload)
            break
        except (ValueError, ValidationError, InvalidOperation, json.JSONDecodeError) as exc:
            parse_failure = exc
            if attempt == 0:
                if response is not None:
                    messages.append(("assistant", str(getattr(response, "content", "") or "")[:2000]))
                messages.append(("human", "Your previous response did not match the requested command fields. Return one complete result using the requested structured fields only."))
                continue
            break
        except Exception:
            # Provider/network errors are not JSON-format failures. Keep them
            # visible in logs but do not let them crash the product-command path.
            logger.warning(
                "Product command model call failed (provider=%s model=%s); no mutation will be attempted",
                settings.chat_provider, settings.chat_model, exc_info=True,
            )
            return _command_fallback(
                message, pending_create=pending_create, sale_intent=sale_intent
            )

    if parsed is None:
        logger.warning(
            "Product command model returned an unusable structured response; no mutation will be attempted (%s)",
            type(parse_failure).__name__ if parse_failure else "unknown",
        )
        return _command_fallback(
            message, pending_create=pending_create, sale_intent=sale_intent
        )

    if parsed.action == "none":
        return _empty()

    if parsed.action == "sell":
        currency = _normalize_currency(parsed.currency)
        sale_price = (
            format(parsed.sale_unit_price.quantize(Decimal("0.01")), ".2f")
            if parsed.sale_unit_price is not None else None
        )
        clarification = parsed.needs_clarification
        clarification_message = parsed.clarification_message
        # A model must not turn field labels into color/merchant values. This
        # is a small schema-sanity check, not natural-language extraction.
        reserved_labels = {
            "quantity", "qty", "units", "unit", "price", "cost", "color", "colour",
            "الكمية", "كمية", "العدد", "عدد", "السعر", "سعر", "الثمن", "لون", "اللون",
        }
        model_color = parsed.color_name
        if model_color and normalize_command_text(model_color).strip().casefold() in reserved_labels:
            model_color = None
        model_merchant = parsed.merchant_identifier
        if model_merchant and normalize_command_text(model_merchant).strip().casefold() in reserved_labels:
            model_merchant = None
        # Never let generic product fields leak into a destructive sale. If
        # the model failed to separate sale fields from catalog fields, stop
        # and ask instead of treating a missing sale quantity as a full-batch sale.
        generic_values_in_sale = any(value is not None for value in (
            parsed.price, parsed.price_delta, parsed.quantity, parsed.quantity_delta,
        ))
        if generic_values_in_sale:
            clarification = True
            clarification_message = clarification_message or (
                "لم أتمكن من فصل كمية البيع وسعره عن حقول المنتج بدقة. أعد إرسال الكمية والسعر بوضوح. لم يتم البيع."
                if parsed.lang == "ar" else
                "I couldn't reliably separate the sale quantity and sale price from product fields. Please restate them. Nothing was sold."
            )
        if parsed.sale_quantity is None or parsed.sale_quantity <= 0:
            clarification = True
            clarification_message = clarification_message or (
                "اذكر كمية البيع كعدد صحيح أكبر من صفر. لم يتم البيع."
                if parsed.lang == "ar" else
                "Specify a whole sale quantity greater than zero. Nothing was sold."
            )
        if not model_merchant:
            clarification = True
            clarification_message = clarification_message or (
                "إلى أي تاجر تريد البيع؟ اذكر اسم التاجر أو المنصة. لم يتم بيع أي شيء."
                if parsed.lang == "ar" else
                "Which merchant should receive this sale? Nothing was sold."
            )
        if parsed.currency is not None and not re.fullmatch(r"[A-Z]{3}", currency):
            clarification = True
            clarification_message = clarification_message or (
                "رمز العملة غير صالح. استخدم رمزاً من ثلاثة أحرف مثل EGP أو USD. لم يتم البيع."
                if parsed.lang == "ar" else
                "The currency code is invalid. Use a three-letter code such as EGP or USD. Nothing was sold."
            )
        result = _empty()
        result.update({
            "action": "sell",
            "sale_quantity": parsed.sale_quantity,
            "sale_unit_price": sale_price,
            "merchant_identifier": model_merchant,
            "color_name": model_color,
            "color_hex": parsed.color_hex,
            "currency": currency,
            "currency_explicit": parsed.currency is not None,
            "lang": parsed.lang,
            "needs_clarification": clarification,
            "clarification_message": clarification_message,
        })
        return result

    try:

        currency = _normalize_currency(parsed.currency)
        # User-labelled color values are authoritative over any model-extracted
        # color. This prevents a chat parser from replacing an explicit color
        # with a different inferred value. The photo-detected color is selected
        # later by the graph only when these explicit fields are absent.
        explicit_attributes = extract_color_and_merchant(message)
        if explicit_attributes.get("color_name"):
            # If the user explicitly named a color but did not provide HEX, do
            # not keep a conflicting HEX guessed by the command LLM. The graph
            # resolves known names locally or asks for HEX for custom names.
            explicit_color_name = explicit_attributes["color_name"]
            explicit_color_hex = explicit_attributes.get("color_hex")
        else:
            explicit_color_name = parsed.color_name
            explicit_color_hex = explicit_attributes.get("color_hex") or parsed.color_hex

        result = {
            "action": parsed.action,
            "price": (
                format(parsed.price.quantize(Decimal("0.01")), ".2f")
                if parsed.price is not None
                else None
            ),
            "price_delta": (
                format(parsed.price_delta.quantize(Decimal("0.01")), ".2f")
                if parsed.price_delta is not None
                else None
            ),
            "quantity": parsed.quantity,
            "quantity_delta": parsed.quantity_delta,
            "merchant_identifier": None if parsed.action == "create" else parsed.merchant_identifier,
            "color_name": explicit_color_name,
            "color_hex": explicit_color_hex,
            "needs_clarification": parsed.needs_clarification,
            "clarification_message": parsed.clarification_message,
            "currency": currency,
            "currency_explicit": bool(
                re.search(r"\b(?:EGP|USD|EUR|GBP|SAR|AED|JOD|KWD|QAR|OMR|BHD|CAD|AUD|LE|L\.E)\b|[$€£]|جنيه|دولار|يورو|ريال|درهم", message, re.I)
            ),
            "product_prop_id": parsed.product_prop_id,
            # Model parsing is advisory; never let it turn attribute-based batch
            # selection into an implicit new receipt. The user must say so.
            "create_new_batch": bool(parsed.create_new_batch and _explicit_new_batch_requested(message)),
        }

        if (parsed.price is not None or parsed.price_delta is not None) and not re.fullmatch(r"[A-Z]{3}", currency):
            result["currency_error"] = "رمز العملة غير صالح. استخدم ثلاثة أحرف مثل EGP أو USD أو EUR."
        return result
    except (ValueError, ValidationError, InvalidOperation, json.JSONDecodeError) as exc:
        logger.warning(
            "Parsed product command failed local validation; no mutation will be attempted (%s)",
            type(exc).__name__,
        )
        return _command_fallback(message, pending_create=pending_create)
    except Exception:
        logger.warning("Product command normalization failed; no mutation will be attempted", exc_info=True)
        return _command_fallback(message, pending_create=pending_create)
