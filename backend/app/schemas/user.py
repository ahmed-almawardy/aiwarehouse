from  __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, EmailStr, ConfigDict, Field, field_validator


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

