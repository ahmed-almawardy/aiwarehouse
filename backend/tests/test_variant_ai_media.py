# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""The product's photo is its first variant's first photo; AI-generated photos and videos belong to variants.

Needs PostgreSQL (``TEST_DATABASE_URL``).
"""
from pathlib import Path
from uuid import UUID, uuid4

from tests.test_add_inventory import _jpeg, _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)


async def _generated(world, product_id: str, prop_id: str, name: str, kind: str = "photo") -> str:
    """An AI-generated file saved on a variant, as the assistant does."""
    from app.models.entities import ProductProp
    from app.services.media import add_media

    folder = world.media / "products" / product_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(_jpeg((200, 10, 200)) if kind == "photo" else b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 40)
    async with world.factory() as db:
        prop = await db.get(ProductProp, UUID(prop_id))
        row = await add_media(db, UUID(product_id), prop, kind=kind, path=Path(path), generated=True)
        await db.commit()
        return str(row.id)


@needs_db
async def test_ai_media_is_listed_per_variant_and_never_becomes_a_photo(world):
    tag = uuid4().hex[:6]
    product = (await _post(world, _payload(
        _variant(world.noon.id, f"AI-1-{tag}"), _variant(world.noon.id, f"AI-2-{tag}", color_name="أبيض", color_hex="#ffffff"),
        name=f"Vase {tag}"))).json()["product"]
    first, second = product["product_props"]
    cover = product["cover_url"]
    assert cover == first["photos"][0]["url"] and product["photo_count"] == 2
    assert first["generated_photos"] == [] and first["generated_videos"] == []

    image = await _generated(world, product["id"], second["id"], "ai-1.jpg")
    await _generated(world, product["id"], second["id"], "ai-1.mp4", kind="video")
    listed = (await world.client.get("/api/v1/products/identity", params={"name": f"Vase {tag}", "brand": "Samsung"})).json()["product"]
    second = listed["product_props"][1]
    assert [item["url"].rsplit("/", 1)[-1] for item in second["generated_photos"]] == ["ai-1.jpg"]
    assert len(second["generated_videos"]) == 1
    assert len(second["photos"]) == 1 and len(second["videos"]) == 0  # the variant's own media are apart
    assert listed["cover_url"] == cover and listed["photo_count"] == 2  # AI media are not the product's photo, nor counted
    assert listed["images"] == [img for img in listed["images"] if img["image_type"] == "original"]  # nothing AI at product level

    # An AI photo can be removed even though the variant keeps a single photo of its own.
    assert (await world.client.delete(f"/api/v1/products/{product['id']}/media/{image}")).status_code == 204


@needs_db
async def test_the_product_photo_follows_the_first_photo_of_the_first_variant(world):
    tag = uuid4().hex[:6]
    product = (await _post(world, _payload(_variant(world.noon.id, f"CV-{tag}", photo_count=2), name=f"Bowl {tag}"))).json()["product"]
    variant = product["product_props"][0]
    first, second = variant["photos"]
    assert product["cover_url"] == first["url"]
    # More photos on the variant do not change the product's photo...
    extra = await world.client.post(f"/api/v1/products/{product['id']}/props/{variant['id']}/image",
                                    files={"file": ("x.jpg", _jpeg((1, 2, 3)), "image/jpeg")})
    assert extra.json()["product"]["cover_url"] == first["url"]
    # ...removing that first photo moves it to the next one.
    assert (await world.client.delete(f"/api/v1/products/{product['id']}/media/{first['id']}")).status_code == 204
    listed = (await world.client.get("/api/v1/products/identity", params={"name": f"Bowl {tag}", "brand": "Samsung"})).json()["product"]
    assert listed["cover_url"] == second["url"]
    assert [image["url"] for image in listed["images"]] == [second["url"]]  # one product photo, the same file
