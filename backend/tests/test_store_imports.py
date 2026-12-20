"""Add store: the store page readers, reading a whole store (from our server, and from the person's browser when the
store refuses our server), the preview's checks, Confirm (new and updated products, quantity and price applied only
when chosen), Auto-confirm, the per-person New / Updated badges and the dealer pages. The stores are never contacted:
every request is answered by the fake Amazon / Noon of test_product_import (httpx.MockTransport)."""
from __future__ import annotations

import asyncio
import gzip
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.base import Base
from app.models.entities import (
    ImportMark, Merchant, Product, ProductProp, ProductPropsMerchantsSku, StockReceipt, StoreImport, StoreImportItem, User,
)
from app.services.product_import import web
from app.services.product_import.stores import amazon_next, amazon_results, noon_hits, store_kind
from app.services.store_import import drafts, runner, saving
from tests.test_product_import import DB_URL, _handler, needs_db

SELLER = "https://www.amazon.eg/s?me=A2WWYETF725FVC&language=en&marketplaceID=ARBP9OOSHTCHU"
NOON_STORE = "https://www.noon.com/egypt-en/p-86264/"


def _results(asins: list[str], next_href: str | None) -> str:
    """A results page shaped like Amazon's: result elements (with an ad between them) and the pager."""
    cards = "".join(
        f'<div data-asin="{asin}" data-index="{index}" data-component-type="s-search-result" class="sg-col s-result-item">'
        f'<div class="s-card"><a class="a-link-normal s-no-outline" href="/-/en/Box/dp/{asin}/ref=sr_1_{index}">'
        f'<img class="s-image" src="https://m.media-amazon.com/images/I/x.jpg"></a></div></div>'
        + ('<div data-asin="" data-component-type="sp-sponsored-result"><a href="/dp/B0ADVERT00">Ad</a></div>' if index == 1 else "")
        for index, asin in enumerate(asins, start=1)
    )
    pager = (f'<a href="{next_href}" class="s-pagination-item s-pagination-next s-pagination-button">Next</a>' if next_href
             else '<span class="s-pagination-item s-pagination-next s-pagination-disabled">Next</span>')
    return f'<html><body><div class="s-main-slot s-result-list">{cards}</div><span class="s-pagination-strip">{pager}</span></body></html>'


RESULTS = {
    "1": _results(["B0H8QVNW89", "B0H8QVNW90"], "/s?me=A2WWYETF725FVC&page=2&language=en"),  # two colours of one product
    "2": _results(["B0MISSING1"], None),  # a product the store no longer has
}


def _stores(seen: list[str], *, refuse_server: bool = False):
    products = _handler(seen)

    def handle(request: httpx.Request) -> httpx.Response:
        if refuse_server and request.url.host in ("www.amazon.eg", "www.noon.com"):
            seen.append(str(request.url))
            return httpx.Response(503, text="<html>validateCaptcha</html>")
        if request.url.host == "www.amazon.eg" and request.url.path in ("/s", "/-/en/s"):
            seen.append(str(request.url))
            return httpx.Response(200, text=RESULTS[request.url.params.get("page", "1")], headers={"content-type": "text/html"})
        if request.url.host == "www.noon.com" and "p-86264" in request.url.path:
            seen.append(str(request.url))
            return httpx.Response(200, json={"hits": [{"sku": "N70386260V", "url": "iphone-17-mist-blue"},
                                                      {"sku": "N70386261V", "url": "iphone-17-black"}], "nbPages": 1})
        return products(request)
    return handle


@pytest.fixture
def fake_stores(monkeypatch, tmp_path):
    seen: list[str] = []
    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(_stores(seen)))
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    return seen


# ---- readers --------------------------------------------------------------------------------------------------------

def test_store_links_are_told_apart_from_product_links():
    assert store_kind(SELLER) == "amazon"
    assert store_kind("https://www.amazon.eg/-/en/s?k=box") == "amazon"
    assert store_kind("https://www.amazon.eg/dp/B0H8QVNW89") is None  # a product, not a store
    assert store_kind(NOON_STORE) == "noon"
    assert store_kind("https://www.noon.com/egypt-en/iphone-17/N70386260V/p/") is None
    assert store_kind("https://example.com/s?me=1") is None and store_kind("ftp://www.amazon.eg/s") is None


def test_amazon_results_and_pager():
    assert amazon_results(RESULTS["1"]) == ["B0H8QVNW89", "B0H8QVNW90"]  # results only, not the ad
    assert amazon_next(RESULTS["1"], SELLER) == "https://www.amazon.eg/s?me=A2WWYETF725FVC&page=2&language=en"
    assert amazon_next(RESULTS["2"], SELLER) is None  # the last page's "Next" is disabled
    assert amazon_results('<a href="/-/en/x/dp/B0AAAAAAA1/ref=1">x</a><a href="/dp/B0AAAAAAA1?x">again</a>') == ["B0AAAAAAA1"]


def test_noon_catalogue_hits():
    hits, pages = noon_hits({"hits": [{"sku": "N1AAAAAAAA", "url": "a"}, {"sku": ""}, "x"], "nbPages": 3})
    assert hits == [("a", "N1AAAAAAAA")] and pages == 3
    assert noon_hits(None) == ([], 1)


# ---- reading a store ------------------------------------------------------------------------------------------------

@pytest_asyncio.fixture
async def database(fake_stores):
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as db:
        dealer = Merchant(name="Cairo Store", slug="cairo-store", merchant_type="dealer", is_active=True)
        user = User(email=f"admin-{uuid4().hex[:6]}@example.com", role="admin", is_active=True)
        db.add_all([dealer, user])
        await db.commit()
    yield SimpleNamespace(factory=factory, dealer=dealer, user=user, seen=fake_stores)
    await engine.dispose()


async def _new_import(database, urls, *, auto_confirm=False) -> StoreImport:
    async with database.factory() as db:
        store_import = StoreImport(merchant_id=database.dealer.id, urls=urls, status="running", auto_confirm=auto_confirm,
                                   state=runner.new_state(urls))
        db.add(store_import)
        await db.commit()
        return store_import


async def _items(database, store_import) -> list[StoreImportItem]:
    async with database.factory() as db:
        return (await db.scalars(select(StoreImportItem).where(StoreImportItem.store_import_id == store_import.id)
                                 .order_by(StoreImportItem.position))).all()


async def _status(database, store_import) -> StoreImport:
    async with database.factory() as db:
        return await db.get(StoreImport, store_import.id)


@needs_db
async def test_a_whole_store_is_read_page_after_page_and_a_failing_product_is_skipped(database):
    store_import = await _new_import(database, [SELLER])
    assert await runner.run(database.factory, store_import.id) == "ready"
    done = await _status(database, store_import)
    assert done.status == "ready" and done.state["pages"] == 2 and done.state["read"] == 2
    items = await _items(database, store_import)
    # Two colours of one product listed apart are read once (the first one brings both); the missing one is skipped.
    assert [item.status for item in items] == ["ready", "skipped"]
    product, skipped = items
    assert skipped.error_reason == "not_a_product" and "B0MISSING1" in skipped.source_url
    data = product.data
    assert data["product"]["name"] == "Lingerie Storage Box with 24 Compartments" and data["product"]["category"] == "Lingerie Organisers"
    assert [variant["sku"] for variant in data["variants"]] == ["B0H8QVNW89", "B0H8QVNW90"]
    assert product.outcome == "new"
    # Each variant keeps its own page in the store (to open the original).
    assert [variant["source_url"] for variant in data["variants"]] == ["https://www.amazon.eg/dp/B0H8QVNW89", "https://www.amazon.eg/dp/B0H8QVNW90"]
    # Every photo was downloaded and kept with the import (re-encoded as JPEG).
    files = [photo["file"] for variant in data["variants"] for photo in variant["photos"]]
    assert files and all(files) and all((runner.photo_folder(store_import.id) / name).is_file() for name in files)
    # The grey variant shows no stock count: its quantity is missing (yellow), nothing is wrong (red).
    assert "variants.v2.quantity" in data["check"]["missing"] and not data["check"]["errors"]
    assert drafts.state_of(data) == "missing"


@needs_db
async def test_a_noon_store_reads_each_product_once(database):
    store_import = await _new_import(database, [NOON_STORE])
    assert await runner.run(database.factory, store_import.id) == "ready"
    items = await _items(database, store_import)
    assert len(items) == 1  # the Black product came with the Mist Blue one (Noon's colours)
    assert {variant["sku"] for variant in items[0].data["variants"]} >= {"N70386260V-1", "N70386261V-1"}
    links = {variant["sku"]: variant["source_url"] for variant in items[0].data["variants"]}
    assert links["N70386260V-1"] == "https://www.noon.com/egypt-en/iphone-17-mist-blue/N70386260V/p/"  # each colour's own page
    assert links["N70386261V-1"] == "https://www.noon.com/egypt-en/iphone-17-black/N70386261V/p/"
    assert any("p-86264" in url and "page=1" in url for url in database.seen)


@needs_db
async def test_a_store_that_refuses_our_server_is_read_through_the_persons_browser(database, monkeypatch):
    refused: list[str] = []
    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(_stores(refused, refuse_server=True)))
    store_import = await _new_import(database, [SELLER])
    assert await runner.run(database.factory, store_import.id) == "browser"
    assert (await _status(database, store_import)).status == "needs_browser"
    # The photos still come from the image host (our server can reach it).
    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(_stores(database.seen)))
    target, pages = None, {}
    answer = await runner.browser_step(database.factory, store_import.id, None, {})
    for _ in range(40):  # each round: the pages the step asked for, added to those it had
        if answer.get("done"):
            break
        if answer["target"] != target:
            target, pages = answer["target"], {}
        for need in answer["need"]:
            pages[need["key"]] = {"status": 200, "text": _browser_fetch(need["url"]), "cookies": need["cookies"]}
        answer = await runner.browser_step(database.factory, store_import.id, target, pages)
    assert answer.get("done")
    done = await _status(database, store_import)
    assert done.status == "ready" and done.state["pages"] == 2
    assert done.error is None  # why it went on in the browser is not shown once it is done
    assert [item.status for item in await _items(database, store_import)] == ["ready", "skipped"]


def _browser_fetch(url: str) -> str:
    """What the person's browser gets: the fake store's pages."""
    request = httpx.Request("GET", url)
    response = _stores([])(request)
    return response.text


# ---- checks and Confirm ---------------------------------------------------------------------------------------------

async def _complete(database, item: StoreImportItem) -> None:
    async with database.factory() as db:
        row = await db.get(StoreImportItem, item.id)
        data = {**row.data, "variants": [dict(variant) for variant in row.data["variants"]]}
        data["product"] = {**data["product"], "name_ar": data["product"]["name_ar"] or "صندوق تخزين"}
        for variant in data["variants"]:
            variant["quantity"] = variant["quantity"] or "6"
            variant["color_hex"] = variant["color_hex"] or "#808080"
            variant["description_ar"] = variant["description_ar"] or "وصف"
        data["product"]["description_ar"] = data["product"]["description_ar"] or "وصف"
        await drafts.check(db, data)
        row.data = data
        await db.commit()


@needs_db
async def test_checks_tell_errors_from_missing_fields():
    data = drafts.draft_from({"source": "amazon", "name": "Box", "variants": [
        {"sku": "A1", "price": "abc", "quantity": 2, "color_name": "Red", "photos": []},
        {"sku": "a1", "price": "10.00", "quantity": None, "color_name": "Blue", "photos": []},
    ]}, auto_confirm=False)
    data["variants"][0]["color_hex"] = "red"
    found = drafts.check_fields(data)
    assert found["errors"] == {"variants.v1.price": "price_invalid", "variants.v1.color_hex": "color_invalid", "variants.v2.sku": "sku_repeated"}
    assert {"product.name_ar", "product.category", "variants.v2.quantity", "variants.v1.photos", "variants.v2.color_hex"} <= set(found["missing"])
    data["variants"][1]["include"] = False  # a variant left out is not checked
    assert "variants.v2.quantity" not in drafts.check_fields(data)["missing"]


@needs_db
async def test_confirm_saves_new_products_then_a_new_import_updates_them_only_as_chosen(database):
    store_import = await _new_import(database, [SELLER])
    await runner.run(database.factory, store_import.id)
    item = (await _items(database, store_import))[0]
    await _complete(database, item)
    result = await saving.save(database.factory, store_import.id, database.user.id)
    assert result == {"saved": 1, "failed": 0, "left": 0}
    assert (await _status(database, store_import)).status == "saved"
    async with database.factory() as db:
        product = await db.scalar(select(Product).where(Product.name == "Lingerie Storage Box with 24 Compartments"))
        props = (await db.scalars(select(ProductProp).where(ProductProp.product_id == product.id).order_by(ProductProp.created_at))).all()
        assert product.merchant_id == database.dealer.id  # the dealer is where it came from
        assert [prop.quantity for prop in props] == [3, 6]
        skus = (await db.scalars(select(ProductPropsMerchantsSku).where(ProductPropsMerchantsSku.prop_id.in_([prop.id for prop in props])))).all()
        assert {(row.sku, row.merchant_id) for row in skus} == {("B0H8QVNW89", database.dealer.id), ("B0H8QVNW90", database.dealer.id)}
        assert all(prop.photo_path for prop in props)  # the kept photos became the variants' photos
        assert [prop.source_url for prop in props] == ["https://www.amazon.eg/dp/B0H8QVNW89", "https://www.amazon.eg/dp/B0H8QVNW90"]
        marks = (await db.scalars(select(ImportMark).where(ImportMark.product_id == product.id))).all()
        assert sorted((mark.kind, mark.product_prop_id is None) for mark in marks) == [("new", False), ("new", False), ("new", True)]
        price_before = (await db.scalar(select(StockReceipt.unit_price).where(StockReceipt.product_prop_id == props[0].id)))

    # The same store again: the product is found by its SKUs. The store now says 3 and 299.00 for Beige: the same; the
    # grey one shows no stock (nothing to change). Change the Beige price and quantity in the draft, then choose.
    again = await _new_import(database, [SELLER])
    await runner.run(database.factory, again.id)
    item = (await _items(database, again))[0]
    assert item.data["product_id"] == str(product.id) and item.outcome == "unchanged"
    async with database.factory() as db:
        row = await db.get(StoreImportItem, item.id)
        data = {**row.data, "variants": [dict(variant) for variant in row.data["variants"]]}
        data["variants"][0].update(quantity="9", price="310.00", color_name="Sand")
        await drafts.check(db, data)
        row.data, row.outcome = data, drafts.outcome(data)
        await db.commit()
        assert row.outcome == "updated"
        assert drafts.changes(data)["variants"] == {"v1": ["color_name", "quantity", "price"]}
    assert await saving.save(database.factory, again.id, database.user.id) == {"saved": 1, "failed": 0, "left": 0}
    async with database.factory() as db:
        beige = await db.get(ProductProp, props[0].id)
        assert (beige.color_name, beige.quantity) == ("Sand", 3)  # quantity not applied: unchanged
        assert await db.scalar(select(StockReceipt.unit_price).where(StockReceipt.product_prop_id == beige.id)) == price_before

    # A third time, applying the quantity and the price: a correction, and the units in stock repriced.
    third = await _new_import(database, [SELLER])
    await runner.run(database.factory, third.id)
    item = (await _items(database, third))[0]
    async with database.factory() as db:
        row = await db.get(StoreImportItem, item.id)
        data = {**row.data, "variants": [dict(variant) for variant in row.data["variants"]]}
        data["variants"][0].update(quantity="9", price="310.00", apply_quantity=True, apply_price=True)
        await drafts.check(db, data)
        row.data = data
        await db.commit()
    assert (await saving.save(database.factory, third.id, database.user.id))["saved"] == 1
    async with database.factory() as db:
        beige = await db.get(ProductProp, props[0].id)
        assert beige.quantity == 9
        receipts = (await db.scalars(select(StockReceipt).where(StockReceipt.product_prop_id == beige.id))).all()
        assert any(row.receipt_type == "adjustment" and row.quantity == 6 for row in receipts)
        assert {str(row.unit_price) for row in receipts if row.receipt_type == "initial"} == {"310.00"}
        updated = (await db.scalars(select(ImportMark).where(ImportMark.store_import_id == third.id))).all()
        assert sorted((mark.kind, mark.product_prop_id is None) for mark in updated) == [("updated", False), ("updated", True)]


@needs_db
async def test_confirm_waits_while_a_product_is_red_or_yellow_and_auto_confirm_saves_only_what_is_complete(database):
    store_import = await _new_import(database, [SELLER])
    await runner.run(database.factory, store_import.id)
    assert await saving.save(database.factory, store_import.id, database.user.id) == {"saved": 0, "failed": 0, "left": 1}
    async with database.factory() as db:
        assert await db.scalar(select(func.count(Product.id))) == 0
    # Auto-confirm saves what is complete and leaves the rest on the preview.
    assert (await saving.save(database.factory, store_import.id, database.user.id, only_complete=True))["saved"] == 0
    item = (await _items(database, store_import))[0]
    await _complete(database, item)
    assert (await saving.save(database.factory, store_import.id, database.user.id, only_complete=True))["saved"] == 1


# ---- the API --------------------------------------------------------------------------------------------------------

@pytest_asyncio.fixture
async def api(database, monkeypatch):
    from app.api.dependencies import get_current_user
    from app.db.session import get_db
    from app.main import app
    from app.services import background_jobs

    monkeypatch.setattr(settings, "background_jobs_mode", "inline")
    user = SimpleNamespace(id=database.user.id, role="admin", email=database.user.email)

    async def override_db():
        async with database.factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield SimpleNamespace(client=client, user=user, jobs=background_jobs)
    app.dependency_overrides.clear()


async def _wait(api, import_id: str, *, until=("ready", "saved", "needs_browser")) -> dict:
    for _ in range(200):
        body = (await api.client.get(f"/api/v1/store-imports/{import_id}")).json()
        if body["status"] in until:
            return body
        await asyncio.sleep(0.1)
    raise AssertionError(f"the import is still {body['status']}")


@needs_db
async def test_the_preview_api_edits_and_confirms_an_import(api, database):
    response = await api.client.post("/api/v1/store-imports", json={"urls": ["https://www.amazon.eg/dp/B0H8QVNW89"], "dealer": "X"})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "unsupported_store"  # a product, not a store
    response = await api.client.post("/api/v1/store-imports", json={"urls": [SELLER, SELLER], "dealer": "  New   Dealer "})
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["urls"] == [SELLER] and created["merchant"]["name"] == "New Dealer"  # the dealer is created
    body = await _wait(api, created["id"])
    assert body["status"] == "ready" and body["counts"]["attention"] == 1 and body["counts"]["skipped"] == 1
    assert body["can_confirm"] is False
    row = next(item for item in body["items"] if item["status"] == "ready")
    assert row["state"] == "missing" and row["photo"].startswith("/media/store-imports/")
    assert (await api.client.post(f"/api/v1/store-imports/{created['id']}/confirm")).status_code == 422

    url = f"/api/v1/store-imports/{created['id']}/items/{row['id']}"
    item = (await api.client.get(url)).json()
    assert item["check"]["missing"] and item["variants"][0]["photos"][0]["src"].startswith("/media/store-imports/")
    patch = {"product": {"name_ar": "صندوق", "description_ar": "وصف"},
             "variants": [{"key": variant["key"], "quantity": variant["quantity"] or "4", "color_hex": variant["color_hex"] or "#808080",
                           "description_ar": "وصف"} for variant in item["variants"]]}
    edited = (await api.client.patch(url, json=patch)).json()
    assert edited["state"] == "ready" and not edited["check"]["errors"] and not edited["check"]["missing"]
    bad = (await api.client.patch(url, json={"variants": [{"key": "v1", "price": "12,5"}]})).json()
    assert bad["state"] == "error" and bad["check"]["errors"] == {"variants.v1.price": "price_invalid"}
    await api.client.patch(url, json={"variants": [{"key": "v1", "price": "299.00"}]})
    body = (await api.client.get(f"/api/v1/store-imports/{created['id']}")).json()
    assert body["can_confirm"] is True and body["to_save"] == 1
    response = await api.client.post(f"/api/v1/store-imports/{created['id']}/confirm")
    assert response.status_code == 200, response.text
    body = await _wait(api, created["id"], until=("saved",))
    assert body["counts"]["saved"] == 1

    # The dealer's pages: its products and imports.
    dealers = (await api.client.get("/api/v1/dealers")).json()["items"]
    dealer = next(item for item in dealers if item["name"] == "New Dealer")
    assert dealer["products"] == 1 and dealer["imports"] == 1
    page = (await api.client.get(f"/api/v1/dealers/{dealer['id']}")).json()
    assert page["imports"][0]["status"] == "saved" and page["imports"][0]["created_by"] == database.user.email
    products = (await api.client.get(f"/api/v1/dealers/{dealer['id']}/products", params={"search": "lingerie"})).json()
    assert products["total"] == 1 and products["items"][0]["variants"] == 2

    # Badges: "new" for this person until they open the product.
    product_id = products["items"][0]["id"]
    badges = (await api.client.get("/api/v1/product-badges", params={"product_ids": f"{product_id},nonsense"})).json()
    assert badges[product_id]["kind"] == "new" and set(badges[product_id]["variants"].values()) == {"new"}
    assert (await api.client.post(f"/api/v1/product-badges/{product_id}/seen")).status_code == 204
    assert (await api.client.get("/api/v1/product-badges", params={"product_ids": product_id})).json() == {}


@needs_db
async def test_the_browser_sends_photos_our_server_could_not_get(api, database):
    created = (await api.client.post("/api/v1/store-imports", json={"urls": [SELLER], "dealer": "Cairo Store"})).json()
    await _wait(api, created["id"])
    body = (await api.client.get(f"/api/v1/store-imports/{created['id']}")).json()
    row = next(item for item in body["items"] if item["status"] == "ready")
    url = f"/api/v1/store-imports/{created['id']}/items/{row['id']}"
    photo = (await api.client.get(url)).json()["variants"][0]["photos"][0]["url"]
    async with database.factory() as db:  # as if our server could not download this one
        item = await db.get(StoreImportItem, row["id"])
        data = {**item.data, "variants": [{**variant, "photos": [{**entry, "file": None if entry["url"] == photo else entry["file"]}
                                                                 for entry in variant["photos"]]} for variant in item.data["variants"]]}
        item.data = data
        await db.commit()
    assert (await api.client.get(url)).json()["variants"][0]["photos"][0]["src"] == photo  # shown from the store meanwhile
    from tests.test_product_import import _photo
    answer = await api.client.post(f"/api/v1/store-imports/{created['id']}/photos", data={"url": photo},
                                   files={"file": ("p.jpg", _photo(), "image/jpeg")})
    assert answer.status_code == 200 and answer.json()["items"] == 1
    refused = await api.client.post(f"/api/v1/store-imports/{created['id']}/photos", data={"url": "https://example.com/x.jpg"},
                                    files={"file": ("p.jpg", _photo(), "image/jpeg")})
    assert refused.status_code == 422  # only the stores' image hosts
    # Several photos sent at the same moment (the page sends four at a time): none overwrites another.
    async with database.factory() as db:
        item = await db.get(StoreImportItem, row["id"])
        item.data = {**item.data, "variants": [{**variant, "photos": [{**entry, "file": None} for entry in variant["photos"]]}
                                               for variant in item.data["variants"]]}
        await db.commit()
        urls = [entry["url"] for variant in item.data["variants"] for entry in variant["photos"]]
    assert len(urls) >= 3
    answers = await asyncio.gather(*(api.client.post(f"/api/v1/store-imports/{created['id']}/photos", data={"url": address},
                                                     files={"file": ("p.jpg", _photo(), "image/jpeg")}) for address in urls))
    assert all(answer.status_code == 200 for answer in answers)
    after = (await api.client.get(url)).json()
    assert all(entry["file"] for variant in after["variants"] for entry in variant["photos"])
    # The person's own photo for a variant, then one store photo removed: the photos kept, in their order.
    added = (await api.client.post(f"{url}/variants/v2/photos", files={"file": ("mine.jpg", _photo((0, 200, 0)), "image/jpeg")})).json()
    photos = added["variants"][1]["photos"]
    assert photos[-1]["url"].startswith("upload:") and photos[-1]["src"].startswith("/media/store-imports/")
    kept = [photos[-1]["url"]]
    edited = (await api.client.patch(url, json={"variants": [{"key": "v2", "photos": kept}]})).json()
    assert [photo["url"] for photo in edited["variants"][1]["photos"]] == kept
    not_photo = await api.client.post(f"{url}/variants/v2/photos", files={"file": ("x.jpg", b"text", "image/jpeg")})
    assert not_photo.status_code == 422
    # Cancel keeps what was read; discard removes the import (and its photos), not saved products.
    assert (await api.client.post(f"/api/v1/store-imports/{created['id']}/cancel")).json()["status"] == "ready"
    assert (await api.client.delete(f"/api/v1/store-imports/{created['id']}")).status_code == 204
    assert (await api.client.get(f"/api/v1/store-imports/{created['id']}")).status_code == 404


@needs_db
async def test_the_browser_endpoint_reads_pages_from_the_persons_browser(api, monkeypatch):
    refused: list[str] = []
    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(_stores(refused, refuse_server=True)))
    created = (await api.client.post("/api/v1/store-imports", json={"urls": [SELLER], "dealer": "Browser Dealer", "auto_confirm": True})).json()
    body = await _wait(api, created["id"])
    assert body["status"] == "needs_browser"
    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(_stores([])))
    target, pages, answer = None, [], {}
    for _ in range(40):
        bundle = gzip.compress(json.dumps({"target": target, "pages": pages}).encode())
        answer = (await api.client.post(f"/api/v1/store-imports/{created['id']}/browser", files={"bundle": ("b.json.gz", bundle, "application/gzip")})).json()
        if answer.get("done"):
            break
        if answer["target"] != target:
            target, pages = answer["target"], []
        pages = [*pages, *({"key": need["key"], "status": 200, "text": _browser_fetch(need["url"]), "cookies": need["cookies"]} for need in answer["need"])]
    assert answer.get("done")
    body = await _wait(api, created["id"], until=("ready", "saved"))
    # Auto-confirm: nothing was complete (the grey colour has no stock count), so it all waits on the preview.
    assert body["status"] == "ready" and body["counts"]["attention"] == 1


@needs_db
async def test_a_step_that_fails_before_needing_a_page_is_skipped_in_the_browser_too(database):
    """A link no reader takes (here: a link to another site) fails at once, before asking for any page: it
    is skipped with its reason and the import goes on (it never waits for pages nobody will ask for)."""
    store_import = await _new_import(database, [])
    async with database.factory() as db:
        row = await db.get(StoreImport, store_import.id)
        row.status = "needs_browser"
        row.state = {**runner.new_state([]), "products": ["https://www.example.com/item"], "queued": ["x"]}
        await db.commit()
    answer = await runner.browser_step(database.factory, store_import.id, None, {})
    assert answer == {"done": True}
    items = await _items(database, store_import)
    assert [(item.status, item.error_reason) for item in items] == [("skipped", items[0].error_reason)] and items[0].error_reason
    assert (await _status(database, store_import)).status == "ready"


@needs_db
async def test_an_import_never_stays_saving_after_a_crash(database, monkeypatch):
    store_import = await _new_import(database, [])
    async with database.factory() as db:
        row = await db.get(StoreImport, store_import.id)
        row.status = "saving"
        await db.commit()

    async def broken(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(saving, "_save", broken)
    with pytest.raises(RuntimeError):
        await saving.save(database.factory, store_import.id, None)
    assert (await _status(database, store_import)).status == "ready"  # edits and Confirm are possible again


# ---- speed, and an import nobody reads --------------------------------------------------------------------------------

def _slow_store(monkeypatch, count: int):
    """A store of ``count`` products, each taking longer to read than the one after it (so they finish out of order);
    records how many are read at the same time."""
    links = [f"https://www.amazon.eg/dp/B0SPEED{index:03d}" for index in range(count)]
    seen = {"now": 0, "most": 0, "read": []}

    async def store_page(_http, _url):
        return runner.StorePage(links, None)

    async def product(url):
        seen["now"] += 1
        seen["most"] = max(seen["most"], seen["now"])
        try:
            await asyncio.sleep(0.05 * (count - links.index(url)))
        finally:
            seen["now"] -= 1
        seen["read"].append(url)
        index = links.index(url)
        return {"source": "amazon", "name": f"Speed box {index}", "variants": [
            {"sku": f"B0SPEED{index:03d}", "price": "10.00", "quantity": 1, "color_name": "Red", "photos": []}]}

    monkeypatch.setattr(runner, "read_store_page", store_page)
    monkeypatch.setattr(runner, "import_listing", product)
    return links, seen


@needs_db
async def test_products_are_read_several_at_once_and_kept_in_the_stores_order(database, monkeypatch):
    links, seen = _slow_store(monkeypatch, 8)
    store_import = await _new_import(database, [SELLER])
    assert await runner.run(database.factory, store_import.id) == "ready"
    assert seen["most"] == runner.PRODUCTS_AT_ONCE  # never more, and not one by one
    assert seen["read"][0] != links[0]  # a later product finished first ...
    items = await _items(database, store_import)
    assert [item.source_url for item in items] == links  # ... and the import still lists them as the store does
    assert [item.position for item in items] == list(range(8))
    row = await _status(database, store_import)
    assert row.state["read"] == 8 and row.state["products"] == [] and "lease" not in row.state


@needs_db
async def test_a_reader_holds_the_import_and_a_worker_run_stops_in_time_and_goes_on(database, monkeypatch):
    links, seen = _slow_store(monkeypatch, 6)
    store_import = await _new_import(database, [SELLER])
    async with database.factory() as db:  # another reader holds it: this one leaves it alone
        row = await db.get(StoreImport, store_import.id)
        row.state = {**row.state, "lease": {"by": "someone", "until": __import__("time").time() + 60}}
        await db.commit()
    assert await runner.run(database.factory, store_import.id) == "busy"
    assert seen["read"] == []
    async with database.factory() as db:  # that reader is gone (its lease ran out)
        row = await db.get(StoreImport, store_import.id)
        row.state = {**row.state, "lease": {"by": "someone", "until": 0}}
        await db.commit()
    # A worker's run that is out of time stops after the products it began, and the next run goes on from there.
    assert await runner.run(database.factory, store_import.id, budget=0.0001) == "continue"
    row = await _status(database, store_import)
    assert row.status == "running" and "lease" not in row.state  # given back: the next run takes it at once
    assert await runner.run(database.factory, store_import.id) == "ready"
    assert [item.source_url for item in await _items(database, store_import)] == links
    assert sorted(seen["read"]) == links  # each product read once


@needs_db
async def test_an_import_the_worker_never_takes_is_read_by_the_api(api, database, monkeypatch):
    """The worker is not running (or is an old one that does not know this job): the job waits in Redis forever. The
    preview page's next look at the import starts it in the API, from where it stopped."""
    _slow_store(monkeypatch, 3)
    queued: list[str] = []
    monkeypatch.setattr(settings, "background_jobs_mode", "celery")
    from app.jobs.celery_app import celery_app
    monkeypatch.setattr(celery_app, "send_task", lambda name, **kwargs: queued.append(name))  # accepted, never run
    created = (await api.client.post("/api/v1/store-imports", json={"urls": [SELLER], "dealer": "Slow Worker"})).json()
    assert queued == ["store_imports.run"]
    assert created["status"] == "running" and created["progress"]["starting"] is True
    body = (await api.client.get(f"/api/v1/store-imports/{created['id']}")).json()
    assert body["status"] == "running" and body["progress"]["starting"]  # still within the wait for the worker
    async with database.factory() as db:
        row = await db.get(StoreImport, __import__("uuid").UUID(created["id"]))
        row.state = {**row.state, "lease": {"by": "pending", "until": 0}}  # the wait is over
        await db.commit()
    body = await _wait(api, created["id"])
    assert body["status"] == "ready" and body["total"] == 3
    assert queued == ["store_imports.run"]  # read in the API, not queued again
    async with database.factory() as db:
        from app.models.entities import BackgroundJob
        runners = (await db.scalars(select(BackgroundJob.runner).where(BackgroundJob.resource_id == created["id"]))).all()
        assert sorted(runners) == ["celery", "inline"]


@needs_db
async def test_the_persons_browser_reads_several_products_at_once_one_per_lane(database, monkeypatch):
    """Three lanes: the store page by one of them (the others wait), then a different product each; a lane's claim
    on a product lapses when its tab is gone, and another lane takes the product. Each product is read once."""
    import time as clock

    links, _seen = _slow_store(monkeypatch, 5)
    asked: list[str] = []

    async def captured(url, pages):  # what the browser sent: the product (one page each)
        if url not in pages:
            return {"need": [{"key": url, "url": url, "cookies": False}]}
        asked.append(url)
        return await runner.import_listing(url)

    async def store_page(pages, url):
        if url not in getattr(pages, "pages", {}):
            pages.missing[url] = {"key": url, "url": url, "cookies": False}
            raise runner.ImportProblem("not_captured", "")
        return runner.StorePage(links, None)

    monkeypatch.setattr(runner, "import_captured", captured)
    monkeypatch.setattr(runner, "read_store_page", store_page)
    store_import = await _new_import(database, [SELLER])
    async with database.factory() as db:
        row = await db.get(StoreImport, store_import.id)
        row.status = "needs_browser"
        await db.commit()

    first = await runner.browser_step(database.factory, store_import.id, None, {}, "0")
    assert first["target"] == {"kind": "listing", "url": SELLER}
    assert await runner.browser_step(database.factory, store_import.id, None, {}, "1") == {"wait": True, "target": None, "need": []}
    # The store page read: lane 0 goes on to the first product at once (no extra round), the others take the next ones.
    answers = {"0": await runner.browser_step(database.factory, store_import.id, first["target"], {SELLER: {"status": 200, "text": "", "cookies": False}}, "0")}
    answers["1"] = await runner.browser_step(database.factory, store_import.id, None, {}, "1")
    answers["2"] = await runner.browser_step(database.factory, store_import.id, None, {}, "2")
    assert [answers[lane]["target"]["url"] for lane in "012"] == links[:3]  # a different product each
    # Lane 2's tab is closed: its claim lapses, and lane 1 takes that product after its own.
    async with database.factory() as db:
        row = await db.get(StoreImport, store_import.id)
        claims = dict(row.state["claims"])
        claims[links[2]] = ["2", clock.time() - 1]
        row.state = {**row.state, "claims": claims}
        await db.commit()
    current = {lane: answers[lane] for lane in "01"}
    waits = 0
    for _ in range(30):  # the two lanes in turns, as the page runs them
        if all(answer.get("done") for answer in current.values()):
            break
        for lane, answer in current.items():
            if answer.get("done"):
                continue
            target = answer.get("target")
            pages = {target["url"]: {"status": 200, "text": "", "cookies": False}} if target else {}
            waits += bool(answer.get("wait"))
            current[lane] = await runner.browser_step(database.factory, store_import.id, target, pages, lane)
    assert all(answer.get("done") for answer in current.values())
    assert waits >= 1  # a lane with nothing left waits while the other one finishes
    assert sorted(asked) == links and len(asked) == len(set(asked))  # every product read once
    row = await _status(database, store_import)
    assert row.status == "ready" and "claims" not in row.state
    assert [item.source_url for item in await _items(database, store_import)] == links  # the store's order



# ---- colour names as the colour picker gives them --------------------------------------------------------------------

def test_the_server_names_colours_exactly_as_the_colour_picker():
    """The picker's palette (app/utils/arabicColors.ts) and the server's are the same list, so a colour gets the same
    name on the preview's picker and on the server (2000 colours compared with the picker's own code when written)."""
    import re as regex
    from pathlib import Path

    from app.services.product_import.colors import PICKER_PALETTE, picker_name

    source = (Path(__file__).parents[2] / "app" / "utils" / "arabicColors.ts").read_text(encoding="utf-8")
    palette = source[source.index("const PALETTE"):source.index("type Lab")]
    assert tuple(regex.findall(r"\['([^']+)', '(#[0-9A-F]{6})'\]", palette)) == PICKER_PALETTE
    assert picker_name("#1B0808") == "أسود" and picker_name("#e8a6a6") == "روز جولد" and picker_name("#FFFFFF") == "أبيض"
    assert picker_name("") == "" and picker_name("red") == ""


def test_a_new_variant_with_a_colour_and_no_name_is_named_by_the_picker():
    data = drafts.draft_from({"source": "amazon", "name": "Box", "url": "https://www.amazon.eg/dp/B0AAAAAAA1", "variants": [
        {"sku": "A1", "color_name": None, "color_hex": "#1b0808", "photos": [], "url": "https://www.amazon.eg/dp/B0AAAAAAA1"},
        {"sku": "A2", "color_name": "Mist Blue", "color_hex": "#9CC9F5", "photos": []},  # the store's own name is kept
        {"sku": "A3", "color_name": None, "color_hex": "", "photos": []},  # no colour: nothing to name (the person picks one)
        {"sku": "A4", "color_name": None, "color_hex": "#FFFFFF", "photos": []},
    ]}, auto_confirm=False)
    data["variants"][3]["existing_id"] = "a variant AI Warehouse has"  # keeps its own name
    drafts.name_colours(data)
    assert [variant["color_name"] for variant in data["variants"]] == ["أسود", "Mist Blue", "", ""]
    assert [variant["source_url"] for variant in data["variants"]][:2] == ["https://www.amazon.eg/dp/B0AAAAAAA1"] * 2  # else the product's page


def test_an_import_drafted_before_the_label_existed_shows_it_empty():
    from types import SimpleNamespace

    from app.services.store_import import item_detail

    old = {"include": True, "product": {"name": "Box"}, "variants": [{"key": "v1", "sku": "A1", "color_name": "White", "photos": []}],
           "check": {"errors": {}, "missing": []}}
    row = SimpleNamespace(id=uuid4(), store_import_id=uuid4(), position=0, source_url="https://www.amazon.eg/dp/B0AAAAAAA1",
                          status="ready", outcome="new", data=old, error_reason=None, error_message=None, product_id=None)
    variant = item_detail(row)["variants"][0]
    assert variant["label"] == "" and variant["size"] == "" and variant["color_name"] == "White"


@needs_db
async def test_batch_store_links_are_independent(api, database, monkeypatch):
    launched = []

    async def capture(db, kind, data, **kwargs):
        launched.append(data["import_id"])

    monkeypatch.setattr("app.api.store_imports.enqueue_job", capture)
    endpoint = "/api/v1/store-imports/batch"
    first = {"url": SELLER, "auto_confirm": True}
    for bad in (first, {"url": "https://example.com/" }):
        assert (await api.client.post(endpoint, json={"links": [first, bad]})).status_code == 422
    assert not launched
    response = await api.client.post(endpoint, json={"links": [
        first, {"url": NOON_STORE}, {"url": SELLER + "&page=2", "dealer": " Local  Dealer "},
    ]})
    assert response.status_code == 201, response.text
    ids = response.json()["ids"]
    assert len(set(ids)) == 3 and launched == ids
    for key, url, dealer, auto in zip(ids, [SELLER, NOON_STORE, SELLER + "&page=2"],
                                       ["Amazon", "Noon", "Local Dealer"], [True, False, False]):
        record = (await api.client.get(f"/api/v1/store-imports/{key}")).json()
        assert record["urls"] == [url] and record["merchant"]["name"] == dealer
        assert record["auto_confirm"] is auto
        assert [row["id"] for row in record["group"]] == ids
