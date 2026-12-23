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


@needs_db
async def test_dimensions_variant_attributes_and_units(world):
    client = world.client
    fields = {"packaging_type": "Carton Box", "fragile": False, "units_per_carton": 12}
    for group in ("product", "packaging"):
        for name, unit in zip(("length", "width", "height", "weight"), ("inch", "cm", "meter", "kilos")):
            fields[f"{group}_{name}"] = "1.25"
            fields[f"{group}_{name}_unit"] = unit
    variant = _variant(world.noon.id, "PACK-1", shape="  Round ", material="Fine  cotton")
    created = await _post(world, _payload(variant, **fields))
    assert created.status_code == 201, created.text
    product = created.json()["product"]
    assert all(product[k] == v for k, v in fields.items())
    prop = product["product_props"][0]
    assert (prop["shape"], prop["material"]) == ("Round", "Fine cotton")
    url = f"{BASE}/{product['id']}"
    units = (await client.get(f"{BASE}/categories")).json()["units"]
    assert units["length"].count("inch") == 1 and "inch" not in units["weight"]
    for data in ({"product_length": "0", "product_length_unit": "cm"}, {"product_width": "-1"},
                 {"packaging_weight": "3", "packaging_weight_unit": "meter"}, {"product_height_unit": "cm"},
                 {"packaging_type": "Unknown"}, {"fragile": "yes"}, {"units_per_carton": 1.5},
                 {"units_per_carton": 0}, {"product_length": "1.1"}):
        response = await client.patch(url, json=data)
        assert response.status_code == 422, response.text
    changed = (await client.patch(url, json={"product_length": None, "packaging_type": "Gift Box",
                                            "fragile": True, "packaging_weight": "4.5",
                                            "packaging_weight_unit": "oz"})).json()["product"]
    assert changed["product_length"] is changed["product_length_unit"] is None
    assert changed["fragile"] is True and changed["packaging_type"] == "Gift Box"
    assert changed["packaging_weight"] == "4.5" and changed["product_weight"] == "1.25"
    edited = await client.patch(f"{url}/props/{prop['id']}", json={"shape": None, "material": "Paper"})
    assert edited.status_code == 200, edited.text
    updated = edited.json()["product"]["product_props"][0]
    assert updated["shape"] is None and updated["material"] == "Paper"
    cleared = (await client.patch(url, json=dict.fromkeys(fields))).json()["product"]
    assert all(cleared[key] is None for key in fields)


@needs_db
async def test_bullets_under_each_description(world):
    """Two ordered lists on the product: tidied, optional, and each language is edited on its own."""
    client = world.client
    arabic = ["زجاج  مقاوم للحرارة ", "غطا محكم"]
    created = await _post(world, _payload(_variant(world.noon.id, "BUL-1"), bullets_ar=arabic, bullets_en=["Heat\nresistant glass", "  ", "Tight lid", "Tight lid"]))
    assert created.status_code == 201, created.text
    product = created.json()["product"]
    assert product["bullets_ar"] == ["زجاج مقاوم للحرارة", "غطا محكم"]
    assert product["bullets_en"] == ["Heat resistant glass", "Tight lid", "Tight lid"]  # in order, blank ones dropped, repeats kept
    assert "bullets_en" not in product["product_props"][0]  # the product's only
    url = f"{BASE}/{product['id']}"

    edited = (await client.patch(url, json={"bullets_en": ["Tight lid", "One litre"]})).json()["product"]
    assert edited["bullets_en"] == ["Tight lid", "One litre"] and edited["bullets_ar"] == product["bullets_ar"]
    untouched = (await client.patch(url, json={"finish_type": "Clear"})).json()["product"]
    assert untouched["bullets_en"] == edited["bullets_en"]
    longest = ["x" * 1000] * 200
    assert (await client.patch(url, json={"bullets_ar": longest})).json()["product"]["bullets_ar"] == longest
    for invalid in ({"bullets_ar": ["x" * 1001]}, {"bullets_ar": ["x"] * 201}, {"bullets_ar": "x"}, {"bullets_ar": [1]}, {"bullets_en": [None]}):
        assert (await client.patch(url, json=invalid)).status_code == 422, invalid
    cleared = (await client.patch(url, json={"bullets_ar": [], "bullets_en": None})).json()["product"]
    assert cleared["bullets_ar"] == cleared["bullets_en"] == []

    plain = (await _post(world, _payload(_variant(world.noon.id, "BUL-2"), name="No bullets"))).json()["product"]
    assert plain["bullets_ar"] == plain["bullets_en"] == []
    legacy = await client.post(BASE, json={"name": "JSON create", "price": "5", "quantity": 0, "color_name": "Red", "color_hex": "#FF0000", "bullets_en": ["One"]})
    assert legacy.status_code == 201 and legacy.json()["product"]["bullets_en"] == ["One"], legacy.text
