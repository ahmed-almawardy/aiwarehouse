from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import ConfigDict, BaseModel, Field


class StockMovementReadInlined(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID
    product_prop_id: UUID
    merchant_id: UUID
    quantity_delta: int
    quantity_before: int
    quantity_after:  int
    movement_type:   str
    note: str | None
    actor_user_id: UUID | None
    created_at: datetime



class ProductStockReceive(BaseModel):
    """Explicit stock allocation/receipt; a receiving merchant is mandatory."""
    merchant_id: UUID
    quantity: int = Field(gt=0, le=2_147_483_647)
    product_prop_id: UUID | None = None
    # Supplying a price creates a new ProductProp for this receipt. Quantity is
    # required and color is optional; without a price, select the requested
    # existing batch or fall back to FIFO oldest.
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    color_name: str | None = Field(default=None, min_length=1, max_length=80)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    note: str | None = Field(default=None, max_length=1000)
    mode: str | None = None
