import pytest
from pydantic import ValidationError

from app.schemas import Credentials, RegistrationRequest, SignUpRequest, UserAccessUpdate


def test_credentials_accepts_valid_email_and_password():
    value = Credentials(email="user@example.com", password="a-strong-password-123")
    assert value.email == "user@example.com"


def test_registration_normalizes_valid_phone_number():
    value = RegistrationRequest(
        phone="+20 (100) 123-4567",
        email="user@example.com",
        password="a-strong-password-123",
    )
    assert value.phone == "+201001234567"


@pytest.mark.parametrize("phone", ["123", "abcdefghi", "+123456789012345678901", "+++201001234567"])
def test_registration_rejects_invalid_phone_numbers(phone):
    with pytest.raises(ValidationError):
        RegistrationRequest(phone=phone, email="user@example.com", password="a-strong-password-123")


@pytest.mark.parametrize("phone", ["01012345678", "201012345678", "+21012345678", "+201312345678", "+2010123456789", "+966512345678"])
def test_public_sign_up_takes_only_egyptian_mobiles_with_their_plus_two(phone):
    fields = {"email": "user@example.com", "password": "a-strong-password-123"}
    assert SignUpRequest(phone="+2 010 1234 5678", **fields).phone == "+201012345678"
    with pytest.raises(ValidationError):
        SignUpRequest(phone=phone, **fields)
    with pytest.raises(ValidationError):
        SignUpRequest(phone="+201012345678", role="admin", **fields)


def test_registration_rejects_privilege_fields():
    with pytest.raises(ValidationError):
        RegistrationRequest(
            phone="+201001234567", email="user@example.com", password="a-strong-password-123", role="admin"
        )


def test_registration_rejects_short_password_and_invalid_email():
    with pytest.raises(ValidationError):
        RegistrationRequest(phone="+201001234567", email="user@example.com", password="short")
    with pytest.raises(ValidationError):
        RegistrationRequest(phone="+201001234567", email="not-an-email", password="a-strong-password-123")


def test_user_access_update_accepts_superadmin_for_admin_only():
    result = UserAccessUpdate(role="admin", is_active=True, is_superadmin=True)
    assert result.role == "admin" and result.is_superadmin is True
    ordinary = UserAccessUpdate(role="moderator", is_active=True)
    assert ordinary.is_superadmin is False


@pytest.mark.parametrize("role", ["dev", "owner", "ADMIN"])
def test_user_access_update_rejects_roles_not_selectable_in_review(role):
    with pytest.raises(ValidationError):
        UserAccessUpdate(role=role, is_active=True)


def test_user_access_update_rejects_superadmin_for_non_admin_role():
    with pytest.raises(ValidationError, match="Superadmin can only be enabled"):
        UserAccessUpdate(role="normal", is_active=True, is_superadmin=True)
