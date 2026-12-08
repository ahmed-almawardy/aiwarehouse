"""One product per name + brand: the rule behind "a product cannot be added twice".

Names and brands are compared case-insensitively with collapsed whitespace and unified Arabic letter forms
(أ/إ/آ/ٱ → ا, ة → ه, ى → ي, ؤ → و, ئ → ي; diacritics and tatweel removed). Python normalises the request and
SQL normalises stored rows from the same character tables, so both sides always agree.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Product

_FROM = "أإآٱةىؤئ"
_TO = "ااااهيوي"
_DROP = "".join(chr(code) for code in range(0x064B, 0x0653)) + "ـ"  # harakat + tatweel
_TABLE = str.maketrans(_FROM, _TO, _DROP)


def identity_text(value: str | None) -> str:
    """Comparable form of a product name or brand."""
    return " ".join((value or "").lower().translate(_TABLE).split())


def identity_sql(column):
    """SQL twin of identity_text (PostgreSQL translate() deletes characters that have no replacement)."""
    letters = func.translate(func.lower(func.coalesce(column, "")), _FROM + _DROP, _TO)
    return func.btrim(func.regexp_replace(letters, r"\s+", " ", "g"))


class DuplicateProductError(ValueError):
    """Raised when a name + brand already belongs to another product."""

    def __init__(self, product: Product):
        self.product = product
        super().__init__(
            f"A product named '{product.name}' by '{product.brand or '-'}' already exists. "
            "Open it and add variants instead of adding it again."
        )

    def detail(self) -> dict:
        """HTTP 409 body: a stable code for the dashboard plus the existing product."""
        return {
            "code": "duplicate_product",
            "message": str(self),
            "product_id": str(self.product.id),
            "product_name": self.product.name,
            "product_brand": self.product.brand,
        }


async def find_same_product(
    db: AsyncSession, name: str | None, brand: str | None, *, exclude_id: UUID | str | None = None,
) -> Product | None:
    """The product that already has this name + brand, if any (oldest first)."""
    statement = select(Product).where(
        identity_sql(Product.name) == identity_text(name),
        identity_sql(Product.brand) == identity_text(brand),
    )
    if exclude_id is not None:
        statement = statement.where(Product.id != UUID(str(exclude_id)))
    return await db.scalar(statement.order_by(Product.created_at, Product.id).limit(1))


async def ensure_new_product_identity(
    db: AsyncSession, name: str | None, brand: str | None, *, exclude_id: UUID | str | None = None,
) -> None:
    """Reject a duplicate name + brand. A transaction-scoped advisory lock serialises concurrent requests for the
    same identity, so two simultaneous submits cannot both pass the check; it is released on commit/rollback."""
    key = f"aiwarehouse:product:{identity_text(name)}|{identity_text(brand)}"
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))
    existing = await find_same_product(db, name, brand, exclude_id=exclude_id)
    if existing is not None:
        raise DuplicateProductError(existing)
