from datetime import datetime
from decimal import Decimal
from typing import Literal, Annotated, Optional
from uuid import UUID
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: str = Field(min_length=7, max_length=32)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    role: Annotated[Literal["normal", "admin", "dev", "moderator"], ...] = "normal"
    is_active: Annotated[bool, ...] = False
    is_superadmin: Annotated[bool, ...] = False

    @field_validator("phone")
    @classmethod
    def validate_and_normalize_phone(cls, value: str) -> str:
        import re
        normalized = re.sub(r"[\s().-]", "", value.strip())
        if not re.fullmatch(r"\+?[0-9]{7,20}", normalized):
            raise ValueError("Enter a valid phone number with 7 to 20 digits.")
        return normalized


class UserView(BaseModel):
    id: str
    email: EmailStr
    phone: str | None = None
    role: str = "normal"
    is_superadmin: bool = False
    is_active: bool = False
    created_at: datetime | None = None


class UserAccessUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # User review deliberately excludes the Dev role; only trusted operators
    # can provision Dev accounts through the existing privileged workflow.
    role: str = Field(pattern="^(normal|moderator|admin)$")
    is_active: bool
    is_superadmin: bool = False

    @field_validator("is_superadmin")
    @classmethod
    def superadmin_requires_admin_role(cls, value: bool, info):
        if value and info.data.get("role") != "admin":
            raise ValueError("Superadmin can only be enabled for an Admin account.")
        return value


class UserSuperadminUpdate(BaseModel):
    is_superadmin: bool


class ProductApprovalDecline(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class MemorySettingsPatch(BaseModel):
    enabled: bool


class ConversationCreate(BaseModel):
    title: str = Field(default="New conversation", max_length=160)


class ProductBatchCreate(BaseModel):
    """One separately tracked batch supplied while creating a catalog product."""

    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=0, le=2_147_483_647)
    color_name: str = Field(min_length=1, max_length=80)
    color_hex: str = Field(default="#808080", pattern=r"^#[0-9A-Fa-f]{6}$")
    # Empty/omitted batch price inherits the product's main price.
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    description: str | None = Field(default=None, max_length=5000)


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    brand: str | None = Field(default=None, max_length=160)
    sku: str | None = Field(default=None, max_length=100)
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
    sku: str | None = Field(default=None, max_length=100)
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
        pattern="^(draft|active|inactive)$",
        max_length=30,
    )


class UserRoleUpdate(BaseModel):
    role: str = Field(pattern="^(admin|dev|moderator|normal)$")


class MerchantCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    merchant_type: Literal["marketplace", "website", "dealer", "other"] = "dealer"
    contact_name: str | None = Field(default=None, max_length=160)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=2000)


class MerchantUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    merchant_type: Literal["marketplace", "website", "dealer", "other"] | None = None
    is_active: bool | None = None
    contact_name: str | None = Field(default=None, max_length=160)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=2000)


class ProductPropCreate(BaseModel):
    """Create a price/color/quantity batch without assigning it to a merchant."""
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    quantity: int = Field(ge=0, le=2_147_483_647)
    color_name: str | None = Field(default=None, min_length=1, max_length=80)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    currency: str = Field(default="EGP", min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    note: str | None = Field(default=None, max_length=1000)
    description: str | None = Field(default=None, max_length=5000)


class ProductPropUpdate(BaseModel):
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    color_name: str | None = Field(default=None, min_length=1, max_length=80)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    # Editing the batch quantity changes the product total by the same difference.
    quantity: int | None = Field(default=None, ge=0, le=2_147_483_647)
    description: str | None = Field(default=None, max_length=5000)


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
    note: str | None = Field(default=None, max_length=1000)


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
