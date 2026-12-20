from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, ConfigDict

from .merchant import ProductMerchantStockReadInlined
from .sku import MerchantSkuIn, ProductPropsMerchantsSkuReadInlined
from .stock import StockMovementReadInlined


class ProductPropCreate(BaseModel):
    """Create a price/color/quantity batch without assigning it to a merchant."""
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    quantity: int = Field(ge=0, le=2_147_483_647)
    color_name: str | None = Field(default=None, min_length=1, max_length=80)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    currency: str = Field(default="EGP", min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    note: str | None = Field(default=None, max_length=1000)
    # The Arabic and English descriptions of the variant.
    description_ar: str | None = Field(default=None, max_length=5000)
    description_en: str | None = Field(default=None, max_length=5000)
    merchant_skus: list[MerchantSkuIn] = Field(default_factory=list, max_length=50)
    set_of: int | None = Field(default=None, gt=0, le=1_000_000)  # optional "Set of" (pieces per unit)
    shape: str | None = Field(None, max_length=120)
    material: str | None = Field(None, max_length=120)
    style: str | None = Field(default=None, max_length=80)  # optional, beside the colour
    size: str | None = Field(default=None, max_length=40)
    label: str | None = Field(default=None, max_length=80)  # optional: what else tells the variant apart
    fn_sku: str | None = Field(default=None, max_length=40)  # Amazon's fulfilment code


class ProductPropUpdate(BaseModel):
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    color_name: str | None = Field(default=None, min_length=1, max_length=80)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    # Editing the batch quantity changes the product total by the same difference.
    quantity: int | None = Field(default=None, ge=0, le=2_147_483_647)
    # The Arabic and English descriptions; one alone changes only that one.
    description_ar: str | None = Field(default=None, min_length=1, max_length=5000)
    description_en: str | None = Field(default=None, min_length=1, max_length=5000)
    # When given, replaces the variant's merchant SKU codes.
    merchant_skus: list[MerchantSkuIn] | None = Field(default=None, max_length=50)
    # Sent: the new "Set of"; sent as null: cleared. The same for style, size, label and FN SKU (empty clears too).
    set_of: int | None = Field(default=None, gt=0, le=1_000_000)
    shape: str | None = Field(None, max_length=120)
    material: str | None = Field(None, max_length=120)
    style: str | None = Field(default=None, max_length=80)  # optional, beside the colour
    size: str | None = Field(default=None, max_length=40)
    label: str | None = Field(default=None, max_length=80)
    fn_sku: str | None = Field(default=None, max_length=40)  # Amazon's fulfilment code


class ProductBatchCreate(BaseModel):
    """One separately tracked batch supplied while creating a catalog product."""

    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=0, le=2_147_483_647)
    color_name: str = Field(min_length=1, max_length=80)
    color_hex: str = Field(default="#808080", pattern=r"^#[0-9A-Fa-f]{6}$")
    # Empty/omitted batch price inherits the product's main price.
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    description_ar: str | None = Field(default=None, max_length=5000)
    description_en: str | None = Field(default=None, max_length=5000)
    merchant_skus: list[MerchantSkuIn] = Field(default_factory=list, max_length=50)


class BatchCopyItem(BaseModel):
    source_product_prop_id: UUID
    quantity: int = Field(gt=0, le=2_147_483_647)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class BatchCopyRequest(BaseModel):
    """Restock: new batches copied from existing ones with a new quantity and price."""
    items: list[BatchCopyItem] = Field(min_length=1, max_length=50)


class BatchWithdrawRequest(BaseModel):
    """Send a batch (or part of it) out of inventory to a merchant."""
    merchant_id: UUID
    # Omitted: every unit of the batch that is available (not held by a merchant balance).
    quantity: int | None = Field(default=None, gt=0, le=2_147_483_647)
    # The stock row (Stock In receipt) the units come out of; omitted: the variant's oldest stock rows.
    receipt_id: UUID | None = None
    note: str | None = Field(default=None, max_length=1000)


class StockInRequest(BaseModel):
    """Add stock to one variant, received from one of the variant's merchants."""
    merchant_id: UUID
    quantity: int = Field(gt=0, le=2_147_483_647)
    # Omitted: the variant price. The variant keeps its own price and colour either way. The only price that may be
    # negative (a credit from the merchant).
    unit_price: Decimal | None = Field(default=None, max_digits=12, decimal_places=2)
    note: str | None = Field(default=None, max_length=1000)



class ProductPropReadBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    price: Decimal
    quantity: int
    color_name: str
    color_hex: str
    currency: str
    description_ar: str | None
    description_en: str | None
    photo_path: str | None
    created_at: datetime
    updated_at: datetime


class ProductPropReadFull(ProductPropReadBase):
    # Resolved in app/schemas/__init__.py (product.py imports this module, so no direct import here).
    product: "ProductReadInlined"  # noqa: F821
    merchant_stocks: list[ProductMerchantStockReadInlined]
    stock_movements: list[StockMovementReadInlined]
    sku_rel: list[ProductPropsMerchantsSkuReadInlined]


