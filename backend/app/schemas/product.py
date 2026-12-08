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
    description: str | None



class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    brand: str | None = Field(default=None, max_length=160)
    description: str | None = None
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
    brand: str | None = Field(default=None, max_length=160)
    description: str | None = None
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
    description: str = Field(min_length=1, max_length=5000)
    merchant_skus: list[MerchantSkuIn] = Field(min_length=1, max_length=50)


class InventoryProductIn(BaseModel):
    """Add Inventory payload (sent as the JSON ``payload`` part next to the photos)."""
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    brand: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=20000)
    variants: list[InventoryVariantIn] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def _strip_and_check(self):
        self.name, self.brand, self.description = self.name.strip(), self.brand.strip(), self.description.strip()
        if not (self.name and self.brand and self.description):
            raise ValueError("Product name, brand and description are required.")
        skus = [entry.sku.strip().lower() for variant in self.variants for entry in variant.merchant_skus]
        if len(skus) != len(set(skus)):
            raise ValueError("Every SKU must be unique.")
        return self


class ProductApprovalDecline(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)
