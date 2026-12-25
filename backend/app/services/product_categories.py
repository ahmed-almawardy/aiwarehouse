"""Product categories: a table of names; every product and every subcategory has the id of its category ("Other" without one)."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Attribute, Category, Manufacturer, MeasurementUnit, Product, ProductProp, Subcategory
from app.services.catalog import media_url
from app.services.field_errors import FieldValueError

DEFAULT_CATEGORY = "Other"
MAX_LENGTH = 80
_OTHER = {"other", "أخرى", "اخرى"}  # the default, as typed in either language
#: The names kept in a list of their own, that a user can add to.
OPTIONS = {"manufacturer": Manufacturer, "subcategory": Subcategory, "attribute": Attribute}


async def resolve_category(db: AsyncSession, value) -> Category:
    """The category with this name, added when it is new: spaces tidied, "أخرى" is "Other", and an existing one keeps its spelling."""
    clean = " ".join(str(value or "").split())
    if not clean:
        raise ValueError("Choose the product's category.")
    if len(clean) > MAX_LENGTH:
        raise ValueError(f"A category is at most {MAX_LENGTH} characters.")
    if clean.lower() in _OTHER:
        clean = DEFAULT_CATEGORY
    query = select(Category).where(func.lower(Category.name) == func.lower(clean))
    if existing := await db.scalar(query):
        return existing
    await db.execute(insert(Category).values(name=clean).on_conflict_do_nothing())  # or another editor just added it
    return (await db.scalars(query)).one()


async def chosen_category(db: AsyncSession, category_id=None, name: str | None = None) -> Category:
    """The category a form chose: by its id, or by its name when it is a new one (or comes from a store)."""
    if category_id is None:
        return await resolve_category(db, name)
    if category := await db.get(Category, category_id):
        return category
    raise FieldValueError("Choose an existing category.", field="category_id", reason="category_unknown")


async def _photos(db: AsyncSession, owner) -> dict:
    """A photo to recognise each ``owner`` (a column of Product) by in a list: its newest product's, from that one's first variant with one."""
    rows = (await db.execute(
        select(owner, ProductProp.photo_path).distinct(owner).join(ProductProp, ProductProp.product_id == Product.id)
        .where(owner.is_not(None), func.coalesce(ProductProp.photo_path, "") != "")
        .order_by(owner, Product.created_at.desc(), Product.id, ProductProp.created_at, ProductProp.id)
    )).all()
    return {row_id: media_url(path) for row_id, path in rows if Path(path).is_file()}


async def list_categories(db: AsyncSession) -> list[dict]:
    """Every category with its id, its number of products and a photo of one of them."""
    photos = await _photos(db, Product.category_id)
    rows = (await db.execute(
        select(Category, func.count(Product.id)).outerjoin(Product, Product.category_id == Category.id)
        .group_by(Category.id).order_by(func.lower(Category.name))
    )).all()
    return [{"id": str(row.id), "name": row.name, "products": int(count), "photo_url": photos.get(row.id)} for row, count in rows]


async def ensure_option(db: AsyncSession, kind: str, name: str, category: Category | None = None) -> dict:
    """Return the canonical spelling and ID, even if another editor concurrently added this option."""
    if kind == "category":
        row = await resolve_category(db, name)
        return {"id": str(row.id), "name": row.name}
    model = OPTIONS[kind]
    values = {"name": name}
    query = select(model).where(func.lower(model.name) == func.lower(name))
    if category is not None:
        values["category_id"] = category.id
        query = query.where(Subcategory.category_id == category.id)
    await db.execute(insert(model).values(**values).on_conflict_do_nothing())
    row = (await db.scalars(query)).one()
    return {"id": str(row.id), "name": row.name, **({"category_id": str(category.id), "category": category.name} if category else {})}


async def detail_options(db: AsyncSession) -> dict:
    units = {"length": ["cm", "meter"], "weight": ["grams", "kilos"]}
    for unit in await db.scalars(select(MeasurementUnit).order_by(MeasurementUnit.name)):
        if unit.name not in units[unit.kind]:
            units[unit.kind].append(unit.name)
    manufacturers = await db.scalars(select(Manufacturer).order_by(func.lower(Manufacturer.name)))
    subcategories = await db.execute(select(Subcategory, Category.name).join(Category, Category.id == Subcategory.category_id)
                                     .order_by(func.lower(Subcategory.name)))
    makers, kinds = await _photos(db, Product.manufacturer_id), await _photos(db, Product.subcategory_id)
    attributes = await db.scalars(select(Attribute).order_by(func.lower(Attribute.name)))
    return {
        "units": units,
        "manufacturers": [{"id": str(row.id), "name": row.name, "photo_url": makers.get(row.id)} for row in manufacturers],
        "subcategories": [{"id": str(row.id), "name": row.name, "category_id": str(row.category_id), "category": category,
                           "photo_url": kinds.get(row.id)} for row, category in subcategories],
        "attributes": [{"id": str(row.id), "name": row.name} for row in attributes],
    }


async def validate_details(db: AsyncSession, category_id, details: dict) -> None:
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
        if not subcategory or subcategory.category_id != category_id:
            raise FieldValueError("Choose a subcategory of the selected category.",
                                  field="subcategory_id", reason="subcategory_mismatch")
