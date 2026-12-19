from  __future__ import annotations

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .prop import ProductBatchCreate
from .sku import MerchantSkuIn




class ProductReadInlined(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    brand: str | None
    description_ar: str | None
    description_en: str | None



class ProductCreate(BaseModel):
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


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    name_ar: str | None = Field(default=None, min_length=1, max_length=255)
    brand: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, min_length=1, max_length=80)  # when sent, never blank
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
    """One variant of the Add Inventory form: every field is required, plus at least one merchant SKU."""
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
    style: str | None = Field(default=None, max_length=80)  # optional, beside the colour
    label: str | None = Field(default=None, max_length=80)  # optional: what else tells the variant apart
    size: str | None = Field(default=None, max_length=40)
    fn_sku: str | None = Field(default=None, max_length=40)  # Amazon's fulfilment code
    # How many of the uploaded ``variant_photos`` (taken in order, variant after variant) belong to this variant.
    photo_count: int = Field(ge=1, le=20)


class InventoryProductIn(BaseModel):
    """Add Inventory payload (sent as the JSON ``payload`` part next to the photos)."""
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)  # the English title
    name_ar: str = Field(min_length=1, max_length=255)
    brand: str | None = Field(default=None, max_length=160)  # optional
    category: str = Field(min_length=1, max_length=80)  # required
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
        self.category = " ".join(self.category.split())
        if not self.category:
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
