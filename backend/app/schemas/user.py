from __future__ import annotations

from datetime import datetime
from typing import Literal

from .auth import SignUpRequest

from pydantic import BaseModel, EmailStr, ConfigDict, Field, StrictBool, field_validator, model_validator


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


class UserRoleUpdate(BaseModel):
    role: str = Field(pattern="^(admin|dev|moderator|normal)$")


AccountRole = Literal["normal", "moderator", "admin", "dev"]


class ManagedUserCreate(SignUpRequest):
    role: AccountRole = "normal"
    is_active: StrictBool = True
    is_superadmin: StrictBool = False


class ManagedUserPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr | None = None
    phone: str | None = Field(default=None, min_length=7, max_length=32)
    password: str | None = Field(default=None, min_length=10, max_length=128, repr=False)
    role: AccountRole | None = None
    is_active: StrictBool | None = None
    is_superadmin: StrictBool | None = None

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str | None) -> str | None:
        return SignUpRequest.egyptian_mobile(SignUpRequest.validate_and_normalize_phone(value)) if value is not None else None

    @model_validator(mode="after")
    def validate_fields(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Provide at least one change and omit unchanged fields.")
        return self
