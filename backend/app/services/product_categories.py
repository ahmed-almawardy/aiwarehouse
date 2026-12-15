"""Product categories: a required name on every product (``Product.category``), "Other" for products from before."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Product

DEFAULT_CATEGORY = "Other"
MAX_LENGTH = 80
_OTHER = {"other", "أخرى", "اخرى"}  # the default, as typed in either language


async def resolve_category(db: AsyncSession, value) -> str:
    """The category to store: spaces tidied, "أخرى" is "Other", and an existing category keeps its spelling."""
    clean = " ".join(str(value or "").split())
    if not clean:
        raise ValueError("Choose the product's category.")
    if len(clean) > MAX_LENGTH:
        raise ValueError(f"A category is at most {MAX_LENGTH} characters.")
    if clean.lower() in _OTHER:
        return DEFAULT_CATEGORY
    existing = await db.scalar(select(Product.category).where(func.lower(Product.category) == clean.lower()).limit(1))
    return existing or clean


async def list_categories(db: AsyncSession) -> list[dict]:
    """Every category in use with its number of products, "Other" always included."""
    rows = (await db.execute(
        select(Product.category, func.count()).group_by(Product.category).order_by(func.lower(Product.category))
    )).all()
    items = [{"name": name, "products": int(count)} for name, count in rows]
    if not any(item["name"] == DEFAULT_CATEGORY for item in items):
        items.append({"name": DEFAULT_CATEGORY, "products": 0})
    return items
