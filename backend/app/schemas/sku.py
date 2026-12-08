from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MerchantSkuIn(BaseModel):
    """The code one merchant uses for a variant (row of prop_merchant_sku)."""
    model_config = ConfigDict(extra="forbid")

    merchant_id: UUID
    sku: str = Field(min_length=1, max_length=100)


class ProductPropsMerchantsSkuReadInlined(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str


class PropMerchantSkuRead(ProductPropsMerchantsSkuReadInlined):
    merchant_id: UUID
    prop_id: UUID
    product_id: UUID
