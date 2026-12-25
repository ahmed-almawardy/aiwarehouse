# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Product categories: a table of their own, whose id every product and subcategory has; required on Add / Edit product, never blank.

Needs PostgreSQL (``TEST_DATABASE_URL``).
"""
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models.entities import OTHER_CATEGORY_ID
from tests.test_add_inventory import _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)


@needs_db
async def test_a_new_product_needs_a_category_and_keeps_one_spelling(world):
    tag = uuid4().hex[:6]
    missing = _payload(_variant(world.noon.id, f"CAT-0-{tag}"), name=f"No category {tag}")
    del missing["category"]
    assert (await _post(world, missing)).status_code == 422
    assert (await _post(world, _payload(_variant(world.noon.id, f"CAT-B-{tag}"), name=f"Blank {tag}", category="   "))).status_code == 422

    first = await _post(world, _payload(_variant(world.noon.id, f"CAT-1-{tag}"), name=f"Kettle {tag}", category=f"  Kitchen   {tag} "))
    assert first.status_code == 201, first.text
    assert first.json()["product"]["category"] == f"Kitchen {tag}"
    again = await _post(world, _payload(_variant(world.noon.id, f"CAT-2-{tag}"), name=f"Toaster {tag}", category=f"kitchen {tag}"))
    assert again.json()["product"]["category"] == f"Kitchen {tag}"  # the existing spelling
    other = await _post(world, _payload(_variant(world.noon.id, f"CAT-3-{tag}"), name=f"Thing {tag}", category="أخرى"))
    assert other.json()["product"]["category"] == "Other"

    listed = await world.client.get("/api/v1/products/categories")
    assert listed.status_code == 200
    names = {item["name"]: item["products"] for item in listed.json()["items"]}
    assert names[f"Kitchen {tag}"] == 2 and "Other" in names


@needs_db
async def test_edit_changes_the_category_but_never_empties_it(world):
    tag = uuid4().hex[:6]
    product = (await _post(world, _payload(_variant(world.noon.id, f"CAT-E-{tag}"), name=f"Lamp {tag}", category="Lights"))).json()["product"]
    changed = await world.client.patch(f"/api/v1/products/{product['id']}", json={"category": "Home"})
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert (body.get("product") or body)["category"] == "Home"
    for blank in ("", "   ", None):
        refused = await world.client.patch(f"/api/v1/products/{product['id']}", json={"category": blank})
        assert refused.status_code == 422, blank
    listed = {item["name"] for item in (await world.client.get("/api/v1/products/categories")).json()["items"]}
    assert "Home" in listed


@needs_db
async def test_products_from_before_are_under_other_and_blank_is_refused_by_the_database(world):
    async with world.factory() as db:  # a row written without a category (as before categories existed)
        row = (await db.execute(text(
            "INSERT INTO products (id, name, status, created_at, updated_at) VALUES (gen_random_uuid(), :name, 'draft', now(), now()) RETURNING (SELECT name FROM categories WHERE id = products.category_id)"
        ), {"name": f"Old {uuid4().hex[:6]}"})).scalar_one()
        await db.rollback()
    assert row == "Other"
    async with world.factory() as db:
        try:
            await db.execute(text(
                "INSERT INTO categories (id, name) VALUES (gen_random_uuid(), '  ')"))
            raise AssertionError("a blank category was stored")
        except IntegrityError:
            await db.rollback()


@needs_db
async def test_a_category_is_one_row_and_products_and_subcategories_have_its_id(world):
    tag = uuid4().hex[:6]
    options = "/api/v1/products/detail-options"
    made = await world.client.post(options, json={"kind": "category", "name": f" Garden   {tag} "})
    assert made.status_code == 200, made.text
    garden = made.json()
    assert garden == {"id": garden["id"], "name": f"Garden {tag}"}
    assert (await world.client.post(options, json={"kind": "category", "name": f"GARDEN {tag}"})).json() == garden  # not added twice
    assert (await world.client.post(options, json={"kind": "category", "name": "اخرى"})).json() == {"id": str(OTHER_CATEGORY_ID), "name": "Other"}
    pots = (await world.client.post(options, json={"kind": "subcategory", "name": "Pots", "category_id": garden["id"]})).json()
    assert (pots["category_id"], pots["category"]) == (garden["id"], garden["name"])

    # Saved by its id; the name comes from the table.
    payload = _payload(_variant(world.noon.id, f"CAT-ID-{tag}"), name=f"Pot {tag}", category_id=garden["id"], subcategory_id=pots["id"])
    del payload["category"]
    created = await _post(world, payload)
    assert created.status_code == 201, created.text
    product = created.json()["product"]
    assert (product["category_id"], product["category"], product["subcategory_name"]) == (garden["id"], garden["name"], "Pots")
    async with world.factory() as db:
        assert (await db.execute(text("SELECT count(*) FROM categories WHERE lower(name) = :name"), {"name": f"garden {tag}"})).scalar_one() == 1
        await db.execute(text("UPDATE categories SET name = :name WHERE id = :id"), {"name": f"Garden & patio {tag}", "id": garden["id"]})
        await db.commit()
    url = f"/api/v1/products/{product['id']}"
    renamed = (await world.client.patch(url, json={"name": f"Clay pot {tag}"})).json()["product"]
    assert renamed["category"] == f"Garden & patio {tag}" and renamed["subcategory_id"] == pots["id"]

    # Another category takes its subcategory away; one that does not exist, or none, is refused under the field.
    lights = (await world.client.post(options, json={"kind": "category", "name": f"Lights {tag}"})).json()
    moved = (await world.client.patch(url, json={"category_id": lights["id"]})).json()["product"]
    assert (moved["category"], moved["subcategory_id"]) == (lights["name"], None)
    unknown = await world.client.patch(url, json={"category_id": str(uuid4())})
    assert unknown.status_code == 422 and (unknown.json()["detail"]["field"], unknown.json()["detail"]["reason"]) == ("category_id", "category_unknown")
    assert (await world.client.patch(url, json={"category_id": None})).status_code == 422
    assert (await world.client.patch(url, json={"category_id": lights["id"], "subcategory_id": pots["id"]})).status_code == 422

    # The lists the form suggests from: ids, and a photo of a product where there is one.
    listed = (await world.client.get("/api/v1/products/categories")).json()
    rows = {row["id"]: row for row in listed["items"]}
    assert rows[lights["id"]]["products"] == 1 and rows[lights["id"]]["photo_url"].startswith("/media/")
    assert rows[garden["id"]]["products"] == 0 and rows[garden["id"]]["photo_url"] is None
    assert next(row for row in listed["subcategories"] if row["id"] == pots["id"])["category_id"] == garden["id"]


@needs_db
async def test_the_database_refuses_a_subcategory_of_another_category(world):
    tag = uuid4().hex[:6]
    product = (await _post(world, _payload(_variant(world.noon.id, f"CAT-FK-{tag}"), name=f"Rug {tag}", category="Home"))).json()["product"]
    async with world.factory() as db:
        for statement in (
            "INSERT INTO subcategories (id, category_id, name) VALUES (gen_random_uuid(), gen_random_uuid(), 'Nowhere')",
            "INSERT INTO subcategories (id, name) VALUES (gen_random_uuid(), 'Without one')",
            f"WITH other AS (INSERT INTO subcategories (id, category_id, name) VALUES (gen_random_uuid(), '{OTHER_CATEGORY_ID}', 'Odd {tag}') RETURNING id) "
            f"UPDATE products SET subcategory_id = (SELECT id FROM other) WHERE id = '{product['id']}'",
        ):
            with pytest.raises(IntegrityError):
                await db.execute(text(statement))
            await db.rollback()
