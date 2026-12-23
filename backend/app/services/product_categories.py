"""Product categories: a required name on every product (``Product.category``), "Other" for products from before."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Attribute, Manufacturer, MeasurementUnit, Product, Subcategory
from app.services.field_errors import FieldValueError

DEFAULT_CATEGORY = "Other"
MAX_LENGTH = 80
_OTHER = {"other", "أخرى", "اخرى"}  # the default, as typed in either language
#: The names kept in a list of their own, that a user can add to.
OPTIONS = {"manufacturer": Manufacturer, "subcategory": Subcategory, "attribute": Attribute}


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
    if not existing:
        # A user can create a subcategory before the first product has been saved.
        existing = await db.scalar(select(Subcategory.category).where(func.lower(Subcategory.category) == clean.lower()).limit(1))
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


async def ensure_option(db: AsyncSession, kind: str, name: str, category: str | None = None) -> dict:
    """Return the canonical spelling and ID, even if another editor concurrently added this option."""
    model = OPTIONS[kind]
    values = {"name": name}
    query = select(model).where(func.lower(model.name) == func.lower(name))
    if category is not None:
        values["category"] = category
        query = query.where(Subcategory.category == category)
    await db.execute(insert(model).values(**values).on_conflict_do_nothing())
    row = (await db.scalars(query)).one()
    return {"id": str(row.id), "name": row.name, **({"category": category} if category else {})}


async def detail_options(db: AsyncSession) -> dict:
    units = {"length": ["cm", "meter"], "weight": ["grams", "kilos"]}
    for unit in await db.scalars(select(MeasurementUnit).order_by(MeasurementUnit.name)):
        if unit.name not in units[unit.kind]:
            units[unit.kind].append(unit.name)
    manufacturers = await db.scalars(select(Manufacturer).order_by(func.lower(Manufacturer.name)))
    subcategories = await db.scalars(select(Subcategory).order_by(func.lower(Subcategory.name)))
    attributes = await db.scalars(select(Attribute).order_by(func.lower(Attribute.name)))
    return {
        "units": units,
        "manufacturers": [{"id": str(row.id), "name": row.name} for row in manufacturers],
        "subcategories": [{"id": str(row.id), "name": row.name, "category": row.category} for row in subcategories],
        "attributes": [{"id": str(row.id), "name": row.name} for row in attributes],
    }


async def validate_details(db: AsyncSession, category: str, details: dict) -> None:
    # Persist custom units in the product transaction. Repeated and concurrent saves are idempotent.
    from app.schemas.product import MEASUREMENTS
    units = set()
    for field in MEASUREMENTS:
        unit = details.get(field + "_unit")
        if unit is None:
            continue
        weight = field.endswith("_weight")
        invalid = ("cm", "meter") if weight else ("grams", "kilos")
        if unit.lower() in invalid:
            raise FieldValueError("Choose a compatible unit.", field=field + "_unit", reason="unit_kind")
        units.add(("weight" if weight else "length", unit))
    if units:
        await db.execute(insert(MeasurementUnit).values([dict(kind=k, name=n) for k, n in sorted(units)]).on_conflict_do_nothing())
    manufacturer_id = details.get("manufacturer_id")
    if manufacturer_id and not await db.get(Manufacturer, manufacturer_id):
        raise FieldValueError("Choose an existing manufacturer.", field="manufacturer_id", reason="manufacturer_unknown")
    attribute_ids = {row["attribute_id"] for row in details.get("attributes") or []}
    if attribute_ids and await db.scalar(select(func.count()).where(Attribute.id.in_(attribute_ids))) != len(attribute_ids):
        raise FieldValueError("Choose an existing attribute.", field="attributes", reason="attribute_unknown")
    subcategory_id = details.get("subcategory_id")
    if subcategory_id:
        subcategory = await db.get(Subcategory, subcategory_id)
        if not subcategory or subcategory.category != category:
            raise FieldValueError("Choose a subcategory of the selected category.",
                                  field="subcategory_id", reason="subcategory_mismatch")
