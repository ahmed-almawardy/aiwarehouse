from  __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from .prop import ProductBatchCreate
from .sku import MerchantSkuIn




class ProductReadInlined(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    brand: str | None
    description_ar: str | None
    description_en: str | None



# ISO 3166-1 alpha-2, including dependent territories. Names are localized by the client.
COUNTRY_CODES = frozenset((
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ "
    "BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM "
    "DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS "
    "GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN "
    "KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ "
    "MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM "
    "PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV "
    "SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI "
    "VN VU WF WS YE YT ZA ZM ZW "
).split())


MEASUREMENTS = ('product_length', 'product_width', 'product_height', 'product_weight', 'packaging_length', 'packaging_width', 'packaging_height', 'packaging_weight')
Measurement = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=6, allow_inf_nan=False)]
UnitName = Annotated[str, Field(min_length=1, max_length=40)]
Bullets = Annotated[list[Annotated[str, Field(max_length=1000)]], Field(max_length=200)]
FEATURE_TEXTS = ('recommended_use', 'special_features', 'included_components', 'care_instructions')
FeatureText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]


class ProductAttributeIn(BaseModel):
    """One attribute of a product: which one (by id, from GET /products/categories) and this product's value, never blank."""
    model_config = ConfigDict(extra="forbid")

    attribute_id: UUID
    value: str = Field(max_length=255)

    @field_validator("value")
    @classmethod
    def clean_value(cls, value: str) -> str:
        text = " ".join(value.split())
        if not text:
            raise ValueError("Write the attribute's value.")
        return text


class ProductDetails(BaseModel):
    product_length: Measurement | None = None
    product_length_unit: UnitName | None = None
    product_width: Measurement | None = None
    product_width_unit: UnitName | None = None
    product_height: Measurement | None = None
    product_height_unit: UnitName | None = None
    product_weight: Measurement | None = None
    product_weight_unit: UnitName | None = None
    packaging_length: Measurement | None = None
    packaging_length_unit: UnitName | None = None
    packaging_width: Measurement | None = None
    packaging_width_unit: UnitName | None = None
    packaging_height: Measurement | None = None
    packaging_height_unit: UnitName | None = None
    packaging_weight: Measurement | None = None
    packaging_weight_unit: UnitName | None = None
    units_per_carton: int | None = Field(None, strict=True, gt=0, le=2147483647)
    packaging_type: Literal["Carton Box", "Plastic Bag", "Gift Box", "Shrink Wrap", "Other"] | None = None
    fragile: bool | None = Field(None, strict=True)

    @field_validator(*(k + "_unit" for k in MEASUREMENTS))
    @classmethod
    def normalize_unit(cls, value):
        if value is None:
            return None
        name = " ".join(value.split())
        if not name:
            raise ValueError("Choose a unit.")
        return name

    @model_validator(mode="after")
    def complete_measurements(self):
        for field in MEASUREMENTS:
            if (getattr(self, field) is None) != (getattr(self, field + "_unit") is None):
                raise ValueError(f"Provide both {field} and its unit.")
        return self

    # The numbered list under each description (the Arabic and the English one), in order; null clears it.
    bullets_ar: Bullets | None = None
    bullets_en: Bullets | None = None

    @field_validator("bullets_ar", "bullets_en")
    @classmethod
    def clean_bullets(cls, value: list[str] | None) -> list[str]:
        return [text for bullet in value or [] if (text := " ".join(bullet.split()))]

    manufacturer_id: UUID | None = None
    subcategory_id: UUID | None = None
    finish_type: str | None = Field(None, max_length=160)
    country_of_origin: str | None = None

    @field_validator("country_of_origin")
    @classmethod
    def country_code(cls, value: str | None) -> str | None:
        code = (value or "").strip().upper()
        if code and code not in COUNTRY_CODES:
            raise ValueError("Choose a country from the list.")
        return code or None

    @field_validator("finish_type")
    @classmethod
    def clean_finish(cls, value: str | None) -> str | None:
        return (value or "").strip() or None

    # Features & Attributes, all optional; null (or an empty text or list) clears one.
    recommended_use: FeatureText | None = None
    special_features: FeatureText | None = None
    included_components: FeatureText | None = None
    care_instructions: FeatureText | None = None
    assembly_required: bool | None = Field(None, strict=True)
    attributes: list[ProductAttributeIn] | None = Field(None, max_length=200)

    @field_validator(*FEATURE_TEXTS)
    @classmethod
    def clean_feature(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("attributes")
    @classmethod
    def one_value_each(cls, value: list[ProductAttributeIn] | None) -> list[ProductAttributeIn]:
        if len({row.attribute_id for row in value or []}) != len(value or []):
            raise ValueError("A product has one value for each attribute.")
        return value or []


class ProductCreate(ProductDetails):
    category_id: UUID | None = None  # wins over the name
    category: str = Field(default="Other", min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=255)
    brand: str | None = Field(default=None, max_length=160)
    description_ar: str | None = Field(default=None, max_length=10000)
    description_en: str | None = Field(default=None, max_length=10000)
    color_name: str = Field(min_length=1, max_length=80)
    color_hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    currency: str = Field(default="EGP", min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    barcode: str | None = Field(default=None, max_length=128)
    barcode_format: str | None = Field(default=None, max_length=30)
    # Both are intentionally required: never create a product with invented zero values.
    # No merchant is accepted here; initial quantity remains unassigned until a stock action.
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    quantity: int = Field(ge=0, le=2_147_483_647)
    merchant_id: str | None = Field(None)
    # New dashboard flow: one or more independently defined batches. The legacy
    # fields above remain accepted for older clients and approved chat workflows.
    batches: list[ProductBatchCreate] | None = Field(default=None, min_length=1, max_length=50)


class ProductUpdate(ProductDetails):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    name_ar: str | None = Field(default=None, min_length=1, max_length=255)
    brand: str | None = Field(default=None, max_length=160)
    # The category: its id, or its name (added when it is new). When either is sent, never blank.
    category_id: UUID | None = None
    category: str | None = Field(default=None, min_length=1, max_length=80)
    fn_sku: str | None = Field(default=None, max_length=40)  # optional; empty or null clears it
    # The Arabic and English descriptions; one alone changes only that one.
    description_ar: str | None = Field(default=None, min_length=1, max_length=10000)
    description_en: str | None = Field(default=None, min_length=1, max_length=10000)
    color_name: str | None = Field(default=None, min_length=1, max_length=80)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    product_prop_id: UUID | None = None
    quantity: int | None = Field(default=None, ge=0, le=2_147_483_647)
    merchant_id: UUID | None = None
    status: str | None = Field(
        default=None,
        pattern="^(draft|in_stock|out_of_stock)$",
        max_length=30,
    )



class InventoryVariantIn(BaseModel):
    """One inventory variant with at least one merchant SKU."""
    model_config = ConfigDict(extra="forbid")

    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    quantity: int = Field(ge=0, le=2_147_483_647)
    color_name: str = Field(min_length=1, max_length=80)
    color_hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    currency: str = Field(default="EGP", min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    description_ar: str = Field(min_length=1, max_length=5000)
    description_en: str = Field(min_length=1, max_length=5000)
    merchant_skus: list[MerchantSkuIn] = Field(min_length=1, max_length=50)
    set_of: int | None = Field(default=None, gt=0, le=1_000_000)  # optional "Set of" (pieces per unit)
    shape: str | None = Field(None, max_length=120)
    material: str | None = Field(None, max_length=120)
    style: str | None = Field(default=None, max_length=80)  # optional, beside the colour
    label: str | None = Field(default=None, max_length=80)  # optional: what else tells the variant apart
    size: str | None = Field(default=None, max_length=40)
    fn_sku: str | None = Field(default=None, max_length=40)  # Amazon's fulfilment code
    # How many of the uploaded ``variant_photos`` (taken in order, variant after variant) belong to this variant.
    photo_count: int = Field(ge=1, le=20)


class InventoryProductIn(ProductDetails):
    """Add Inventory payload (sent as the JSON ``payload`` part next to the photos)."""
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)  # the English title
    name_ar: str = Field(min_length=1, max_length=255)
    brand: str | None = Field(default=None, max_length=160)  # optional
    # Required: the category's id, or its name when it is a new one.
    category_id: UUID | None = None
    category: str | None = Field(default=None, max_length=80)
    fn_sku: str | None = Field(default=None, max_length=40)  # optional: Amazon's fulfilment code
    description_ar: str = Field(min_length=1, max_length=10000)
    description_en: str = Field(min_length=1, max_length=10000)
    variants: list[InventoryVariantIn] = Field(min_length=1, max_length=50)
    # No longer used: the product's photo is its first variant's first photo (any ``product_photos`` are ignored).
    photo_count: int = Field(default=0, ge=0, le=20)

    @model_validator(mode="after")
    def _strip_and_check(self):
        self.name, self.name_ar = self.name.strip(), self.name_ar.strip()
        self.description_ar, self.description_en = self.description_ar.strip(), self.description_en.strip()
        self.brand = (self.brand or "").strip() or None
        self.category = " ".join((self.category or "").split()) or None
        if not (self.category_id or self.category):
            raise ValueError("Choose the product's category.")
        if not (self.name and self.name_ar and self.description_ar and self.description_en):
            raise ValueError("The Arabic and English titles and descriptions are required.")
        for variant in self.variants:
            variant.description_ar, variant.description_en = variant.description_ar.strip(), variant.description_en.strip()
            if not (variant.description_ar and variant.description_en):
                raise ValueError("Every variant needs an Arabic and an English description.")
        skus = [entry.sku.strip().lower() for variant in self.variants for entry in variant.merchant_skus]
        if len(skus) != len(set(skus)):
            raise ValueError("Every SKU must be unique.")
        return self


class ProductApprovalDecline(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)
