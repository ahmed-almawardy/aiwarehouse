"""Product detail lookups, create, PATCH and relational integrity against PostgreSQL."""
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.schemas.product import COUNTRY_CODES
from tests.test_add_inventory import _payload, _post, _variant, needs_db, world  # noqa: F401

BASE = "/api/v1/products"


async def option(client, name, category=None):
    response = await client.post(f"{BASE}/detail-options", json={
        "kind": "subcategory" if category else "manufacturer", "name": name, "category": category,
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_country_codes():
    assert len(COUNTRY_CODES) == 249 and {"EG", "US", "PS", "SA", "JP"} <= COUNTRY_CODES


@needs_db
async def test_optional_details_and_category_scoping(world):
    client = world.client
    maker = await option(client, "  Example   Works ")
    assert maker == await option(client, "example works")
    sub = await option(client, " Cases ", "Phones")
    assert sub == await option(client, "cases", "phones")
    other = await option(client, "Cases", "Tablets")
    assert sub["id"] != other["id"]
    catalog = (await client.get(f"{BASE}/categories")).json()
    assert maker in catalog["manufacturers"] and sub in catalog["subcategories"]
    fields = dict(manufacturer_id=maker["id"], subcategory_id=sub["id"], finish_type=" Matte ", country_of_origin="eg")
    created = await _post(world, _payload(_variant(world.noon.id, "CASE-1"), **fields))
    assert created.status_code == 201, created.text
    product = created.json()["product"]
    assert product["manufacturer_name"] == "Example Works" and product["subcategory_name"] == "Cases"
    assert product["country_of_origin"] == "EG" and product["finish_type"] == "Matte"
    url = f"{BASE}/{product['id']}"
    edited = (await client.patch(url, json={"finish_type": "Brushed"})).json()["product"]
    assert edited["manufacturer_id"] == maker["id"] and edited["subcategory_id"] == sub["id"]
    assert edited["finish_type"] == "Brushed" and edited["country_of_origin"] == "EG"
    for invalid in [{"subcategory_id": other["id"]}, {"category": "Tablets", "subcategory_id": sub["id"]},
                    {"country_of_origin": "ZZ"}, {"manufacturer_id": str(uuid4())}, {"finish_type": "x" * 161}]:
        assert (await client.patch(url, json=invalid)).status_code == 422
    async with world.factory() as db:
        with pytest.raises(IntegrityError):
            await db.execute(text("UPDATE products SET category='Tablets' WHERE id=:id"), {"id": product["id"]})
        await db.rollback()
    moved = (await client.patch(url, json={"category": "Tablets"})).json()["product"]
    assert moved["subcategory_id"] is None and moved["subcategory_name"] is None
    changed = (await client.patch(url, json={"subcategory_id": other["id"]})).json()["product"]
    assert changed["subcategory_id"] == other["id"]
    cleared = (await client.patch(url, json=dict.fromkeys(fields))).json()["product"]
    assert all(cleared[key] is None for key in fields)
    assert cleared["manufacturer_name"] is None and cleared["subcategory_name"] is None


@needs_db
async def test_reject_invalid_details_at_create_and_restrict_option_creation(world):
    client = world.client
    sub = await option(client, "Spoons", "Kitchen")
    for invalid in [{"subcategory_id": sub["id"]}, {"country_of_origin": "Egypt"}, {"manufacturer_id": str(uuid4())}]:
        response = await _post(world, _payload(_variant(world.noon.id, "BAD-1"), **invalid))
        assert response.status_code == 422
    for invalid in [{"kind": "subcategory", "name": "Cases"}, {"kind": "manufacturer", "name": "   "}]:
        assert (await client.post(f"{BASE}/detail-options", json=invalid)).status_code == 422
    world.user.role = "normal"
    assert (await client.post(f"{BASE}/detail-options", json={"kind": "manufacturer", "name": "ACME"})).status_code == 403
