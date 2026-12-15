# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Product categories: required on Add / Edit product, never blank; products from before are under "Other".

Needs PostgreSQL (``TEST_DATABASE_URL``).
"""
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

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
            "INSERT INTO products (id, name, status, created_at, updated_at) VALUES (gen_random_uuid(), :name, 'draft', now(), now()) RETURNING category"
        ), {"name": f"Old {uuid4().hex[:6]}"})).scalar_one()
        await db.rollback()
    assert row == "Other"
    async with world.factory() as db:
        try:
            await db.execute(text(
                "INSERT INTO products (id, name, status, category, created_at, updated_at) VALUES (gen_random_uuid(), 'Blank', 'draft', '  ', now(), now())"))
            raise AssertionError("a blank category was stored")
        except IntegrityError:
            await db.rollback()
