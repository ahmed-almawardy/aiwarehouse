"""Starlette-Admin integration for AI Warehouse.

Uses the existing SQLAlchemy 2 async models/session factory and authenticates
against the existing users table and application JWT cookie. Authorization is
reloaded from PostgreSQL on every admin request; roles are never trusted from
client-provided session data.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4
from datetime import datetime, timezone

import jwt
from fastapi import FastAPI
from sqlalchemy import select
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette_admin.auth import AdminUser, AuthProvider, LoginFailed
from starlette_admin.contrib.sqla import Admin, ModelView

from app.core.admin_access import is_admin_action_allowed
from app.core.config import settings
from app.core.permissions import normalize_role
from app.core.security import verify_password
from app.core.account_sessions import get_or_create_account_token
from app.db.session import AsyncSessionLocal
from app.models.entities import Product, ProductProp, ProductBarcode, ProductImage, User, AccountSession, \
    ProductMerchantStock, StockMovement
from app.services.barcodes import new_internal_barcode, write_code128_svg
from app.services.vector_search import delete_product_images

logger = logging.getLogger(__name__)


@dataclass
class WarehouseAdminUser(AdminUser):
    """Identity object attached to request.state by Starlette-Admin."""

    user_id: str = ""
    email: str = ""
    role: str = "normal"
    roles: list[str] = field(default_factory=list)


def _role_permissions(role: str) -> list[str]:
    role = normalize_role(role)
    if role in {"admin", "dev"}:
        return ["read", "create", "edit", "delete", "export", "manage_users"]
    return ["read"]


class WarehouseAuthProvider(AuthProvider):
    """Starlette-Admin username/password provider backed by AI Warehouse users."""

    async def login(
        self,
        username: str,
        password: str,
        remember_me: bool,
        request: Request,
    ) -> None:
        email = username.strip().lower()
        if not email or not password:
            raise LoginFailed("البريد الإلكتروني أو كلمة المرور غير صحيحة.")

        async with AsyncSessionLocal() as db:
            user = await db.scalar(select(User).where(User.email == email))
            if (
                user is None
                or not user.password_hash
                or not verify_password(password, user.password_hash)
            ):
                raise LoginFailed("البريد الإلكتروني أو كلمة المرور غير صحيحة.")
            # Create/reuse the same account-wide seven-day JWT as /api/v1/auth/login.
            token = await get_or_create_account_token(db, user)
            from app.core.security import decode_access_claims
            request.session["user_id"] = str(user.id)
            request.session["account_session_id"] = str(decode_access_claims(token)["jti"])

    async def authenticate(self, request: Request) -> AdminUser | None:
        user_id: UUID | None = None
        expected_session_id: str | None = None

        # First support the panel's own signed session, bound to the exact
        # account-wide JWT session ID rather than just a reusable user ID.
        session_user_id = request.session.get("user_id")
        if session_user_id:
            try:
                user_id = UUID(str(session_user_id))
                expected_session_id = str(request.session.get("account_session_id") or "")
            except ValueError:
                request.session.clear()
                return None

        # Also allow an already-authenticated AI Warehouse browser session.
        if user_id is None:
            token = request.cookies.get("aiw_session")
            if token:
                try:
                    from app.core.security import decode_access_claims
                    claims = decode_access_claims(token)
                    user_id = UUID(claims["sub"])
                    expected_session_id = str(claims["jti"])
                except (jwt.InvalidTokenError, ValueError, KeyError):
                    user_id = None


        if user_id is None:
            return None

        async with AsyncSessionLocal() as db:
            user = await db.get(User, user_id)
            account_session = await db.get(AccountSession, user_id)
            if (user is None or account_session is None or account_session.revoked_at is not None
                or account_session.expires_at <= datetime.now(timezone.utc)
                or not expected_session_id
                or str(account_session.session_id) != expected_session_id):
                request.session.clear()
                return None

            role = normalize_role(user.role)
            # Store only the stable account ID in the signed session. The role
            # is fetched again from PostgreSQL for each authenticated request.
            request.session["user_id"] = str(user.id)
            return WarehouseAdminUser(
                username=user.email,
                user_id=str(user.id),
                email=user.email,
                role=role,
                roles=_role_permissions(role),
            )

    async def logout(self, request: Request) -> None:
        user_id = request.session.get("user_id")
        if user_id:
            async with AsyncSessionLocal() as db:
                session = await db.get(AccountSession, UUID(str(user_id)))
                if session and session.revoked_at is None:
                    session.revoked_at = datetime.now(timezone.utc)
                    await db.commit()
        request.session.clear()


def _request_role(request: Request) -> str:
    admin_user = getattr(request.state, "admin_user", None)
    return normalize_role(getattr(admin_user, "role", None))


class ProductAdmin(ModelView):
    fields = [
        "id",
        "sku",
        "name",
        "brand",
        "description",
        "color_name",
        "color_hex",
        "price",
        "quantity",
        "status",
        "created_at",
        "updated_at",
    ]
    # Aggregate quantity is deliberately visible but never editable here.
    # All positive stock changes must go through a merchant-scoped receipt so
    # product.quantity remains equal to the sum of merchant balances.
    exclude_fields_from_create = ["id", "created_at", "updated_at"]
    exclude_fields_from_edit = ["id", "quantity", "price", "color_name", "color_hex", "created_at", "updated_at"]
    searchable_fields = ["sku", "name", "brand", "description"]
    sortable_fields = ["name", "price", "quantity", "created_at", "updated_at"]
    fields_default_sort = [("created_at", True)]
    page_size = 25
    page_size_options = [25, 50, 100]
    label = "المنتجات"
    name = "Product"
    name_plural = "Products"

    def is_accessible(self, request: Request) -> bool:
        return _request_role(request) in {"admin", "dev", "moderator", "normal"}

    def can_create(self, request: Request) -> bool:
        return is_admin_action_allowed(_request_role(request), "product", "create")

    def can_edit(self, request: Request) -> bool:
        return is_admin_action_allowed(_request_role(request), "product", "edit")

    def can_delete(self, request: Request) -> bool:
        return is_admin_action_allowed(_request_role(request), "product", "delete")

    def can_view_detail(self, request: Request) -> bool:
        return is_admin_action_allowed(_request_role(request), "product", "details")

    def can_export(self, request: Request) -> bool:
        return is_admin_action_allowed(_request_role(request), "product", "export")

    def can_import(self, request: Request) -> bool:
        return False

    async def before_create(self, request: Request, data: dict, obj: Product) -> None:
        """Create a product and unassigned opening batch; merchant is selected later when stocking."""
        import re

        if obj.id is None:
            obj.id = uuid4()
        # Product creation never selects a merchant. The opening quantity is
        # stored on its first ProductProp as unassigned stock. Only Admin/Dev
        # may provide a positive quantity; allocating it to a merchant remains
        # a separate, explicitly merchant-scoped stock action.
        if obj.quantity is None:
            raise ValueError("Enter an explicit initial quantity. Use zero when creating without an opening quantity.")
        if int(obj.quantity) < 0:
            raise ValueError("Initial quantity cannot be negative.")
        if int(obj.quantity) > 0 and _request_role(request) not in {"admin", "dev"}:
            raise ValueError("Only Admin/Dev may provide a positive opening quantity. Merchant selection is not required during product creation.")
        if not obj.color_name or not str(obj.color_name).strip():
            raise ValueError("Product color is required. Set a color in the CatalogAI Products workspace.")
        if not obj.color_hex or not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(obj.color_hex).strip()):
            raise ValueError("Product color must use #RRGGBB format.")
        if obj.price is None or obj.price < 0:
            raise ValueError("A valid non-negative product price is required.")
        # The opening quantity is captured in the ProductProp but is not
        # assigned to any merchant until an explicit stock allocation.
        if not obj.product_props:
            obj.product_props.append(ProductProp(
                price=obj.price,
                quantity=int(obj.quantity),
                color_name=str(obj.color_name).strip(),
                color_hex=str(obj.color_hex).upper(),
                currency=settings.product_currency.upper(),
            ))

        if not any(getattr(item, "is_primary", False) for item in (obj.barcodes or [])):
            barcode_value = new_internal_barcode()
            barcode_path = write_code128_svg(barcode_value, str(obj.id))
            obj.barcodes.append(
                ProductBarcode(
                    product_id=obj.id,
                    value=barcode_value,
                    symbology="CODE_128",
                    source="internal",
                    is_primary=True,
                    file_path=str(barcode_path),
                )
            )
            created_paths = getattr(request.state, "admin_created_barcode_paths", [])
            created_paths.append(str(barcode_path))
            request.state.admin_created_barcode_paths = created_paths

    async def before_edit(self, request: Request, data: dict, obj: Product) -> None:
        """Ignore any direct quantity edit; stock is changed via merchant receipts."""
        for field_name in ("quantity", "price", "color_name", "color_hex"):
            data.pop(field_name, None)
        async with AsyncSessionLocal() as db:
            persisted = await db.execute(
                select(Product.quantity, Product.price, Product.color_name, Product.color_hex)
                .where(Product.id == obj.id)
            )
            row = persisted.first()
        if row is not None:
            obj.quantity = int(row[0])
            obj.price = row[1]
            obj.color_name = row[2]
            obj.color_hex = row[3]

    async def before_delete(self, request: Request, obj: Product) -> None:
        """Capture managed files and Qdrant identity before the row is deleted."""
        product_id = str(obj.id)
        async with AsyncSessionLocal() as db:
            image_paths = (
                await db.scalars(
                    select(ProductImage.image_path).where(ProductImage.product_id == obj.id)
                )
            ).all()
            barcode_paths = (
                await db.scalars(
                    select(ProductBarcode.file_path).where(ProductBarcode.product_id == obj.id)
                )
            ).all()

        artifacts = getattr(request.state, "admin_product_delete_artifacts", {})
        artifacts[product_id] = {
            "image_paths": [str(path) for path in image_paths if path],
            "barcode_paths": [str(path) for path in barcode_paths if path],
        }
        request.state.admin_product_delete_artifacts = artifacts

    async def after_delete_committed(self, request: Request, obj: Product) -> None:
        """Remove vector points and managed files only after the SQL delete commits."""
        product_id = str(obj.id)
        artifacts = getattr(request.state, "admin_product_delete_artifacts", {}).pop(
            product_id, {}
        )
        try:
            await asyncio.to_thread(delete_product_images, product_id)
        except Exception:
            logger.exception("Could not remove Qdrant points for deleted product %s", product_id)

        product_dir = settings.media_dir / "products" / product_id
        await asyncio.to_thread(shutil.rmtree, product_dir, True)
        _safe_unlink_many(artifacts.get("image_paths", []), settings.media_dir)
        _safe_unlink_many(artifacts.get("barcode_paths", []), settings.barcodes_dir)


class ProductBarcodeAdmin(ModelView):
    fields = ["id", "product_id", "value", "symbology", "source", "is_primary", "file_path"]
    searchable_fields = ["value"]
    label = "باركود المنتجات"
    name = "Product barcode"
    name_plural = "Product barcodes"

    def is_accessible(self, request: Request) -> bool:
        return _request_role(request) in {"admin", "dev", "moderator", "normal"}

    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    def can_view_detail(self, request: Request) -> bool:
        return True

    def can_export(self, request: Request) -> bool:
        return False

    def can_import(self, request: Request) -> bool:
        return False


class ProductImageAdmin(ModelView):
    fields = ["id", "product_id", "image_type", "variant", "image_path"]
    label = "صور المنتجات"
    name = "Product image"
    name_plural = "Product images"

    def is_accessible(self, request: Request) -> bool:
        return _request_role(request) in {"admin", "dev", "moderator", "normal"}

    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    def can_view_detail(self, request: Request) -> bool:
        return True

    def can_export(self, request: Request) -> bool:
        return False

    def can_import(self, request: Request) -> bool:
        return False


class UserAdmin(ModelView):
    fields = ["id", "email", "role", "created_at"]
    searchable_fields = ["email"]
    label = "المستخدمون"
    name = "User"
    name_plural = "Users"

    def is_accessible(self, request: Request) -> bool:
        return _request_role(request) in {"admin", "dev"}

    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    def can_view_detail(self, request: Request) -> bool:
        return _request_role(request) in {"admin", "dev"}

    def can_export(self, request: Request) -> bool:
        return False

    def can_import(self, request: Request) -> bool:
        return False


def _safe_unlink_many(paths: list[str], allowed_root: Path) -> None:
    root = allowed_root.resolve()
    for raw_path in paths:
        try:
            path = Path(raw_path).resolve()
            if path.is_relative_to(root) and path.is_file():
                path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove admin-managed file %s", raw_path)


def install_admin_panel(app: FastAPI) -> Admin:
    """Mount Starlette-Admin at /backend-admin, separate from the Nuxt /admin workspace."""
    session_secret = settings.admin_session_secret or settings.jwt_secret
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        session_cookie="aiw_admin_session",
        max_age=8 * 60 * 60,
        same_site=settings.cookie_samesite,
        https_only=settings.cookie_secure,
    )

    admin = Admin(
        session_provider=AsyncSessionLocal,
        title="AI Warehouse Administration",
        base_url="/backend-admin",
        auth_provider=WarehouseAuthProvider(),
        secret_key=session_secret,
    )
    admin.add_view(ProductAdmin(Product, icon="fa-solid fa-box"))
    admin.add_view(ProductBarcodeAdmin(ProductBarcode, icon="fa-solid fa-barcode"))
    admin.add_view(ProductImageAdmin(ProductImage, icon="fa-solid fa-images"))
    admin.add_view(UserAdmin(User, icon="fa-solid fa-users"))
    admin.mount_to(app)
    return admin
