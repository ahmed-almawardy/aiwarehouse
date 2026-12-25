from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: str = Field(min_length=7, max_length=32)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    # Security: no role / is_active / is_superadmin fields. extra="forbid" rejects them (422), so a
    # public sign-up can never grant itself privileges; access is decided later by a superadmin.

    @field_validator("phone")
    @classmethod
    def validate_and_normalize_phone(cls, value: str) -> str:
        import re
        normalized = re.sub(r"[\s().-]", "", value.strip())
        if not re.fullmatch(r"\+?[0-9]{7,20}", normalized):
            raise ValueError("Enter a valid phone number with 7 to 20 digits.")
        return normalized


class SignUpRequest(RegistrationRequest):
    """Sign-up and the Users page: Egyptian mobiles only, always with the +2 the pages fix before the number."""

    @field_validator("phone")
    @classmethod
    def egyptian_mobile(cls, value: str) -> str:
        import re
        if not re.fullmatch(r"\+201[0125][0-9]{8}", value):
            raise ValueError("Enter an Egyptian mobile number: +2, then 11 digits.")
        return value
