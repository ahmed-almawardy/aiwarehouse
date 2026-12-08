from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, EmailStr, ConfigDict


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


class ProductMerchantStockReadInlined(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    merchant_type: str
    is_active: bool
    is_system: bool
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
