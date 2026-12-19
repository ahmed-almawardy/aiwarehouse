"""Import from a store link (Amazon, Noon, Jumia): the readers on sample pages shaped like the stores' real ones, the
host allow-list, skipped fields, the media proxy and the dealer merchant. The stores are never contacted: every
request is answered by an httpx.MockTransport."""
import asyncio
import gzip
import io
import json
import os
import re
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.services.product_import.listing import photo_key
from app.models.entities import Merchant
from app.services import product_import
from app.services.product_import import colors, web
from app.services.product_import.web import ImportProblem, money, stock_count

DB_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL (PostgreSQL) is not set")
IMG = "https://m.media-amazon.com/images/I/"


def _photo(color=(30, 90, 200), size=(40, 40), fmt="JPEG", spot: int | None = None) -> bytes:
    """A product on white. ``spot`` n (0–35) draws a different photo for each n: the product sits elsewhere."""
    if spot is None:
        image, left, top, side = Image.new("RGB", size, (255, 255, 255)), 10, 10, 20
    else:
        image, left, top, side = Image.new("RGB", (80, 80), (255, 255, 255)), spot % 6 * 10, spot // 6 % 6 * 10, 25
    for x in range(left, left + side):
        for y in range(top, top + side):
            image.putpixel((x, y), color)
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def _amazon_page(asin, *, title, price, availability, gallery, lang="en", twister=True):
    images = json.dumps([{"hiRes": f"{IMG}{name}._AC_SL1500_.jpg", "large": f"{IMG}{name}.jpg", "main": {f"{IMG}{name}.jpg": [500, 500]}} for name in gallery])
    values = {"B0H8QVNW89": ["Beige"], "B0H8QVNW90": ["Grey"]} if lang == "en" else {"B0H8QVNW89": ["بيج"], "B0H8QVNW90": ["رمادي"]}
    about = "حول هذا المنتج" if lang == "ar" else "About this item"
    bullets = ["٢٤ جيب للتخزين", "قابل للطي"] if lang == "ar" else ["24 compartments for bras and socks", "Foldable fabric, saves space"]
    return f"""<html><head><title>Amazon.eg</title></head><body>
<div id="wayfinding-breadcrumbs_feature_div"><ul class="a-unordered-list a-horizontal a-size-small">
<li><span class="a-list-item"><a class="a-link-normal a-color-tertiary" href="/home"> Home &amp; Kitchen </a></span></li><li class="a-breadcrumb-divider"><span class="a-list-item">›</span></li>
<li><span class="a-list-item"><a class="a-link-normal a-color-tertiary" href="/storage"> Storage &amp; Organisation </a></span></li><li class="a-breadcrumb-divider"><span class="a-list-item">›</span></li>
<li><span class="a-list-item"><a class="a-link-normal a-color-tertiary" href="/lingerie"> Lingerie Organisers </a></span></li></ul></div>
<div id="centerCol"><h1 id="title"><span id="productTitle" class="a-size-large product-title-word-break">   {title}   </span></h1>
<a id="bylineInfo" class="a-link-normal" href="/stores/Homely">Visit the Homely Store</a>
<div id="corePriceDisplay_desktop_feature_div"><span class="a-price priceToPay"><span class="a-offscreen">EGP{price}</span></span></div>
<input type="hidden" id="twister-plus-price-data-price" value="{price}" />
<div id="availability" class="a-section"><span class="a-size-medium a-color-success"> {availability} </span></div>
<table><tr class="a-spacing-small po-brand"><td class="a-span3"><span class="a-text-bold">Brand</span></td><td class="a-span9"><span class="po-break-word">Homely</span></td></tr></table>
<div id="feature-bullets"><h1>{about}</h1><ul class="a-unordered-list">
{''.join(f'<li><span class="a-list-item"> {line} </span></li>' for line in bullets)}
<li id="replacementPartsFitmentBullet"><span class="a-list-item">Make sure this fits by entering your model number.</span></li></ul></div>
</div>
<div id="productDescription" class="a-section"><p><span>{'منظم أدراج من القماش' if lang == 'ar' else 'A fabric drawer organizer.<br>Keeps lingerie tidy.'}</span></p></div>
<script type="text/javascript">P.when('A').register("ImageBlockATF", function(A){{ var data = {{
'colorImages': {{ 'initial': {images}}},
'colorToAsin': {{'initial': {{}}}},
'videos': [{{"title":"Demo","url":"https://m.media-amazon.com/images/S/vse/demo.hls.m3u8"}},{{"title":"Clip","url":"https://m.media-amazon.com/images/S/vse/clip.mp4"}}],
'heroImage': {{}}  }}; return data; }});</script>
{'<script>P.register("twister-js-init-dpx-data", function() { var dataToReturn = { "dimensionValuesDisplayData" : ' + json.dumps(values) + ', "dimensions" : ["color_name"], "variationDisplayLabels" : {"color_name":"Colour"}, "currentAsin" : "' + asin + '", "colorImages" : {} }; return dataToReturn; });</script>' if twister else ''}
</body></html>"""


AMAZON = {
    "/-/en/dp/B0H8QVNW89": _amazon_page("B0H8QVNW89", title="Lingerie Storage Box with 24 Compartments", price="299.00", availability="Only 3 left in stock - order soon.", gallery=["beige1", "beige2"]),
    "/-/ar/dp/B0H8QVNW89": _amazon_page("B0H8QVNW89", title="صندوق تخزين الملابس الداخلية ٢٤ جيب", price="299.00", availability="متبقي 3 فقط", gallery=["beige1"], lang="ar"),
    "/-/en/dp/B0H8QVNW90": _amazon_page("B0H8QVNW90", title="Lingerie Storage Box with 24 Compartments", price="349.50", availability="In Stock", gallery=["grey1"]),
}

NOON_PRODUCT = {
    "sku": "N70386260V", "product_title": "Apple iPhone 17 Mist Blue 512 Gigabyte Nano + eSIM 5G", "brand": "Apple",
    "feature_bullets": ["6.3-inch Super Retina XDR display", "A19 chip"], "long_description": "<p>The new <b>iPhone 17</b>.</p>",
    "image_keys": ["pzsku/Z31C70CBD5E6F3B5B9CF9Z/45/_/1784038484/1d1bb2c7", "pzsku/Z31C70CBD5E6F3B5B9CF9Z/45/_/1784038484/c38a9ed9"],
    "variants": [{"sku": "N70386260V-1", "variant": "512 GB", "offers": [{"offer_code": "fe026a2b935e413b", "price": 92000, "sale_price": 89800, "stock": 1}]}],
    "groups": [{"code": "colour_name", "name": "Colour", "options": [
        {"name": "Mist Blue", "sku": "N70386260V", "url": "iphone-17-mist-blue/N70386260V/p/"},
        {"name": "Black", "sku": "N70386261V", "url": "iphone-17-black/N70386261V/p/"},
    ]}],
    "specifications": [{"code": "colour_name", "name": "Colour", "value": "Mist Blue"}],
    "breadcrumbs": [{"name": "Electronics & Mobiles"}, {"name": "Mobiles & Accessories"}, {"name": "Mobile Phones"}],
}
NOON_BLACK = {**NOON_PRODUCT, "sku": "N70386261V", "image_keys": ["pzsku/BLACK/1"],
              "variants": [{"sku": "N70386261V-1", "variant": "256 GB", "offers": [{"price": 80000, "stock": 4}]},
                           {"sku": "N70386261V-2", "variant": "512 GB", "offers": [{"sale_price": "88,500.00", "stock": 0}]}]}
NOON_AR = {**NOON_PRODUCT, "product_title": "ابل ايفون 17 ازرق ضبابي 512 جيجابايت", "feature_bullets": ["شاشة 6.3 بوصة"],
           "long_description": "هاتف ايفون الجديد", "groups": [{"code": "colour_name", "name": "اللون", "options": [
               {"name": "أزرق ضبابي", "sku": "N70386260V"}, {"name": "أسود", "sku": "N70386261V"}]}]}

JUMIA_EN = """<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"24PCS Silver Christmas Tree Baubles","sku":"GE810FD2HHUR5NAFAMZ","image":["https://eg.jumia.is/unsafe/fit-in/500x500/filters:fill(white)/product/50/3188331/1.jpg?4242"],"offers":{"@type":"Offer","price":125,"priceCurrency":"EGP"}}</script></head><body>
<div class="brcbs col16 -pts -pbm"><a class="cbs" href="/">Home</a><a class="cbs" href="/home-office/">Home &amp; Office</a><a class="cbs" href="/home-kitchen/">Home &amp; Kitchen</a><a class="cbs" href="/seasonal-decor/">Seasonal Décor</a><a class="cbs" href="/ornament-hooks/">Ornament Hooks</a><span class="cbs">24PCS Silver Christmas Tree Baubles</span></div>
<section class="col12 -df -d-co"><div id="imgs" class="sldr _img _prod">
<a class="itm" href="https://eg.jumia.is/unsafe/fit-in/500x500/filters:fill(white)/product/50/3188331/1.jpg?4242"><img data-src="https://eg.jumia.is/unsafe/fit-in/500x500/filters:fill(white)/product/50/3188331/1.jpg?4242"></a>
<a class="itm" href="https://eg.jumia.is/unsafe/fit-in/500x500/filters:fill(white)/product/50/3188331/2.jpg?4242"></a></div>
<h1 class="-fs20 -pts -pbxs">24PCS Silver Christmas Tree Baubles &amp; Ornaments</h1>
<div class="-pvxs">Brand: <a href="/generic/" class="_more">Generic</a></div>
<span class="-b -ubpt -tal -fs24 -prxs" dir="ltr" data-price="">EGP 125.00</span>
<span class="-tal -gy5 -lthr -fs16" dir="ltr" data-price-old="">EGP 250.00</span>
<p class="-df -i-ctr -fs12 -pbs -rd5">4 units left</p></section>
<div class="markup -mhm -pvl -oxa -sc"><p>A 24-piece set of silver baubles.</p><ul><li>30mm</li><li>Glossy finish</li></ul></div>
<ul class="-pvs -mvxs -phm -lsn"><li class="-pvxs"><span class="-b">SKU</span>: GE810FD2HHUR5NAFAMZ</li><li class="-pvxs"><span class="-b">Color</span>: Silver</li></ul>
<div class="recommendations"><img data-src="https://eg.jumia.is/unsafe/fit-in/300x300/filters:fill(white)/product/99/1/1.jpg?1"></div>
<script>window.__STORE__={"products":[{"sku":"GE810FD2HHUR5NAFAMZ","name":"24PCS Silver Christmas Tree Baubles","brand":{"name":"Generic"},"prices":{"rawPrice":"125.00"},"simples":[{"sku":"GE810FD2HHUR5NAFAMZ-123","isBuyable":true,"prices":{"rawPrice":"125.00"}}]}]};</script>
</body></html>"""
JUMIA_AR = JUMIA_EN.replace("24PCS Silver Christmas Tree Baubles &amp; Ornaments", "24 قطعة كرات شجرة الكريسماس فضية").replace(
    "A 24-piece set of silver baubles.", "مجموعة من 24 كرة فضية لتزيين الشجرة").replace('"name":"24PCS Silver Christmas Tree Baubles","brand"', '"name":"24 قطعة كرات شجرة الكريسماس فضية","brand"').replace(
    '<span class="-b">Color</span>: Silver', '<span class="-b">اللون</span>: فضي')


def _handler(seen: list[str]):
    pictures: dict[str, int] = {}  # one picture per store photo (its sizes share it), each a different one

    def handle(request: httpx.Request) -> httpx.Response:
        url, path = str(request.url), request.url.path
        seen.append(url)
        host = request.url.host
        if host == "www.amazon.eg":  # any page address with /dp/<ASIN> is that product, in English unless it says /-/ar/
            asin = re.search(r"/dp/([A-Z0-9]{10})", path)
            key = f"/-/{'ar' if path.startswith('/-/ar/') else 'en'}/dp/{asin.group(1) if asin else ''}"
            return httpx.Response(200, text=AMAZON[key], headers={"content-type": "text/html; charset=utf-8"}) if key in AMAZON else httpx.Response(404)
        if host == "amzn.eu":
            return httpx.Response(301, headers={"location": "https://www.amazon.eg/-/en/Lingerie/dp/B0H8QVNW89/ref=sr_1_1?th=1"})
        if host == "www.noon.com" and path.startswith("/_svc/catalog/api/v3/u/"):
            product = NOON_AR if request.headers.get("x-locale") == "ar-eg" else (NOON_BLACK if "N70386261V" in path else NOON_PRODUCT)
            return httpx.Response(200, json={"product": product})
        if host == "www.jumia.com.eg":
            return httpx.Response(200, text=JUMIA_AR if path.startswith("/ar/") else JUMIA_EN, headers={"content-type": "text/html"})
        if host in ("m.media-amazon.com", "f.nooncdn.com", "eg.jumia.is"):
            if path.endswith(".mp4"):
                return httpx.Response(200, content=b"\x00\x00\x00\x18ftypmp42" + b"\0" * 64, headers={"content-type": "video/mp4"})
            if "grey" in path:
                return httpx.Response(200, content=_photo((128, 128, 128), fmt="PNG"), headers={"content-type": "image/gif"})
            spot = pictures.setdefault(photo_key(url), len(pictures))
            return httpx.Response(200, content=_photo(spot=spot), headers={"content-type": "image/jpeg"})
        return httpx.Response(599)
    return handle


@pytest.fixture
def stores(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(_handler(seen)))
    return seen


def test_money_and_stock_texts():
    assert str(money("EGP 1,299.00")) == "1299.00"
    assert str(money("١٬٢٩٩٫٥٠ ج.م.")) == "1299.50"
    assert str(money("1.299,90 EGP")) == "1299.90"
    assert money("Free") is None and money(None) is None
    assert stock_count("Only 3 left in stock - order soon.") == 3
    assert stock_count("4 units left") == 4
    assert stock_count("متبقي 2 فقط - اطلبه الآن.") == 2
    assert stock_count("Currently unavailable.") == 0
    assert stock_count("In Stock") is None


def test_colour_from_name_then_photo():
    assert colors.hex_from_name("Black") == "#111111"
    assert colors.hex_from_name("Mist Blue") == colors.hex_from_name("blue")
    assert colors.hex_from_name("أسود") == "#111111"
    assert colors.hex_from_name("Multicolour") is None
    red, green, blue = (int(colors.hex_from_photo(_photo((200, 40, 40)))[i:i + 2], 16) for i in (1, 3, 5))
    assert red > 150 and green < 90 and blue < 90  # the subject, not the white background


async def test_amazon_product_with_two_colours(stores):
    data = await product_import.import_listing("https://www.amazon.eg/-/en/Lingerie/dp/B0H8QVNW89/ref=sr_1_1?crid=X&th=1")
    assert data["source"] == "amazon" and data["merchant_name"] == "Amazon"
    assert data["name"] == "Lingerie Storage Box with 24 Compartments" and data["name_ar"].startswith("صندوق")
    assert data["brand"] == "Homely"
    assert data["description_en"].startswith("• 24 compartments for bras and socks\n• Foldable fabric")
    assert "Make sure this fits" not in data["description_en"] and "Keeps lingerie tidy." in data["description_en"]
    assert data["description_ar"].startswith("• ٢٤ جيب")
    assert data["photos"] == [f"{IMG}beige1._AC_SL1500_.jpg", f"{IMG}beige2._AC_SL1500_.jpg"]
    assert data["videos"] == ["https://m.media-amazon.com/images/S/vse/clip.mp4"]  # the streamed (.m3u8) one cannot be imported
    beige, grey = data["variants"]
    assert (beige["sku"], beige["color_name"], beige["color_name_ar"], beige["price"], beige["quantity"]) == ("B0H8QVNW89", "Beige", "بيج", "299.00", 3)
    assert (grey["sku"], grey["color_name"], grey["color_name_ar"], grey["price"], grey["quantity"]) == ("B0H8QVNW90", "Grey", "رمادي", "349.50", None)
    assert beige["color_hex"] == colors.hex_from_name("beige") and grey["color_hex"] == colors.hex_from_name("grey")
    assert grey["photos"] == [f"{IMG}grey1._AC_SL1500_.jpg"]
    assert data["category"] == "Lingerie Organisers"  # the most specific step of the breadcrumb
    assert data["skipped"] == ["quantity"]  # the grey one only says "In Stock"
    assert not any(variant["sku_generated"] for variant in data["variants"])


async def test_amazon_short_link_is_followed(stores):
    data = await product_import.import_listing("https://amzn.eu/d/abc123")
    assert data["variants"][0]["sku"] == "B0H8QVNW89"


async def test_noon_colours_each_with_their_sizes(stores):
    url = "https://www.noon.com/egypt-en/iphone-17-mist-blue-512-gigabyte-nano-esim-5g-with-facetime-middle-east-version/N70386260V/p/?o=fe026a2b935e413b"
    data = await product_import.import_listing(url)
    assert data["merchant_name"] == "Noon" and data["brand"] == "Apple"
    assert data["name_ar"].startswith("ابل ايفون") and data["description_ar"].startswith("• شاشة")
    assert data["description_en"] == "• 6.3-inch Super Retina XDR display\n• A19 chip\n\nThe new iPhone 17 ."
    assert data["photos"][0] == "https://f.nooncdn.com/p/pzsku/Z31C70CBD5E6F3B5B9CF9Z/45/_/1784038484/1d1bb2c7.jpg"
    blue, black_256, black_512 = data["variants"]
    assert (blue["color_name"], blue["color_name_ar"], blue["price"], blue["quantity"], blue["options"]) == ("Mist Blue", "أزرق ضبابي", "89800.00", 1, None)
    assert (black_256["sku"], black_256["options"], black_256["price"], black_256["quantity"]) == ("N70386261V-1", "256 GB", "80000.00", 4)
    assert (black_512["price"], black_512["quantity"], black_512["color_name_ar"]) == ("88500.00", 0, "أسود")
    assert black_256["photos"] == ["https://f.nooncdn.com/p/pzsku/BLACK/1.jpg"]
    assert data["category"] == "Mobile Phones"
    assert data["skipped"] == []


async def test_jumia_product(stores):
    url = "https://www.jumia.com.eg/generic-24pcs-silver-christmas-tree-baubles-30mm-hanging-ball-ornaments-133881305.html"
    data = await product_import.import_listing(url)
    assert data["merchant_name"] == "Jumia"
    assert data["name"] == "24PCS Silver Christmas Tree Baubles" and data["name_ar"] == "24 قطعة كرات شجرة الكريسماس فضية"
    assert data["brand"] is None  # "Generic" is not a brand
    assert data["description_en"] == "A 24-piece set of silver baubles.\n30mm\nGlossy finish"
    assert data["photos"] == [
        "https://eg.jumia.is/unsafe/fit-in/680x680/filters:fill(white)/product/50/3188331/1.jpg?4242",
        "https://eg.jumia.is/unsafe/fit-in/680x680/filters:fill(white)/product/50/3188331/2.jpg?4242",
    ]  # the gallery only: not the recommendations
    (variant,) = data["variants"]
    assert (variant["sku"], variant["color_name"], variant["color_name_ar"], variant["price"], variant["quantity"]) == (
        "GE810FD2HHUR5NAFAMZ-123", "Silver", "فضي", "125.00", 4)
    assert variant["color_hex"] == "#C0C0C0" and variant["photos"] == data["photos"]
    assert data["category"] == "Ornament Hooks"  # not "Home", not the product
    assert data["skipped"] == ["brand"]


async def test_missing_fields_are_skipped_and_a_sku_is_generated(stores, monkeypatch):
    page = _amazon_page("B0H8QVNW89", title="Plain box", price="", availability="In Stock", gallery=["plain"], twister=False)
    page = page.replace('<tr class="a-spacing-small po-brand">', "<tr>").replace("Visit the Homely Store", "")
    monkeypatch.setitem(AMAZON, "/-/en/dp/B0H8QVNW89", page)
    monkeypatch.delitem(AMAZON, "/-/ar/dp/B0H8QVNW89")
    data = await product_import.import_listing("https://www.amazon.eg/dp/B0H8QVNW89")
    (variant,) = data["variants"]
    assert variant["sku"] == "B0H8QVNW89" and variant["price"] is None and variant["color_name"] is None and variant["color_hex"] is None
    assert data["skipped"] == ["name_ar", "brand", "description_ar", "price", "quantity", "color"]
    listing = product_import.Listing(source="jumia", url="x", name="X", variants=[product_import.ImportedVariant(), product_import.ImportedVariant(sku="A")])
    product_import.complete(listing)
    generated = product_import.result(listing, {})["variants"][0]
    assert generated["sku_generated"] and generated["sku"].startswith("JUM-")


@pytest.mark.parametrize("url", [
    "https://example.com/dp/B0H8QVNW89", "ftp://www.amazon.eg/dp/B0H8QVNW89", "https://amazon.eg.evil.com/dp/B0H8QVNW89",
    "https://www.noon.com/egypt-en/search/?q=phone", "https://www.jumia.com.eg/phones/",
])
async def test_links_that_are_not_store_products_are_refused(stores, url):
    with pytest.raises(ImportProblem) as problem:
        await product_import.import_listing(url)
    assert problem.value.reason in ("unsupported_url", "not_a_product")
    assert not any("example.com" in seen or "evil.com" in seen for seen in stores)


async def test_redirects_leaving_the_stores_and_captchas_are_refused(monkeypatch):
    def handle(request):
        if request.url.host == "amzn.eu":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(503, text="<form action='/errors/validateCaptcha'>Type the characters you see</form>")
    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(handle))
    with pytest.raises(ImportProblem) as problem:
        await product_import.import_listing("https://amzn.eu/d/x")
    assert problem.value.reason == "unsupported_url"
    with pytest.raises(ImportProblem) as problem:
        await product_import.import_listing("https://www.amazon.eg/dp/B0H8QVNW89")
    assert (problem.value.reason, problem.value.status) == ("store_blocked", 502)


async def test_media_proxy_reads_only_store_media(stores):
    body, kind = await product_import.fetch_photo(f"{IMG}grey1._AC_SL1500_.jpg")
    assert kind == "image/jpeg" and Image.open(io.BytesIO(body)).format == "JPEG"  # an image in another format becomes a JPEG
    with pytest.raises(ImportProblem):
        await product_import.fetch_photo("https://example.com/a.jpg")
    kind, chunks = await product_import.open_video("https://m.media-amazon.com/images/S/vse/clip.mp4", 1024)
    assert kind == "video/mp4" and b"ftyp" in b"".join([chunk async for chunk in chunks])
    with pytest.raises(ImportProblem) as problem:
        await product_import.open_video("https://m.media-amazon.com/images/S/vse/clip.mp4", 10)
    assert problem.value.reason == "media_too_large"


@pytest_asyncio.fixture
async def api(stores):
    from app.api.dependencies import get_current_user
    from app.db.session import get_db
    from app.main import app

    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as db:
        db.add(Merchant(id=uuid4(), name="noon", slug="noon", merchant_type="marketplace", is_active=False))
        await db.commit()
    user = SimpleNamespace(id=None, role="admin")

    async def override_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield SimpleNamespace(client=client, factory=factory, user=user)
    app.dependency_overrides.clear()
    await engine.dispose()


@needs_db
async def test_import_endpoint_creates_only_the_dealer(api):
    response = await api.client.post("/api/v1/product-import", json={"url": "https://www.amazon.eg/dp/B0H8QVNW89"})
    assert response.status_code == 200, response.text
    assert response.json()["merchant"]["name"] == "Amazon" and response.json()["merchant"]["merchant_type"] == "dealer"
    response = await api.client.post("/api/v1/product-import", json={"url": "https://www.noon.com/egypt-en/x/N70386260V/p/"})
    merchant = response.json()["merchant"]
    assert (merchant["name"], merchant["merchant_type"], merchant["is_active"]) == ("noon", "dealer", True)  # the existing one, made a dealer
    async with api.factory() as db:
        assert len((await db.scalars(select(Merchant))).all()) == 2
        from app.models.entities import Product
        assert (await db.scalars(select(Product))).first() is None  # nothing is created before the user confirms
    bad = await api.client.post("/api/v1/product-import", json={"url": "https://example.com/item/1"})
    assert bad.status_code == 422 and bad.json()["detail"]["reason"] == "unsupported_url"
    photo = await api.client.get("/api/v1/product-import/media", params={"url": f"{IMG}beige1._AC_SL1500_.jpg"})
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/jpeg"
    video = await api.client.get("/api/v1/product-import/media", params={"url": "https://m.media-amazon.com/x/clip.mp4", "kind": "video"})
    assert video.status_code == 200 and video.content.startswith(b"\x00\x00\x00\x18ftyp")
    api.user.role = "moderator"
    assert (await api.client.post("/api/v1/product-import", json={"url": "https://www.amazon.eg/dp/B0H8QVNW89"})).status_code == 403


class _FakeBrowser:
    """Stands in for curl_cffi's AsyncSession: answers by URL, records what was requested."""

    def __init__(self, answer):
        self.answer, self.seen, self.closed = answer, [], False

    async def get(self, url, headers=None, allow_redirects=True):
        assert allow_redirects is False  # every hop is checked against the allow-list
        self.seen.append(url)
        found = self.answer(url)
        if isinstance(found, Exception):
            raise found
        status, body, location = found
        return SimpleNamespace(status_code=status, headers={"location": location} if location else {}, content=body.encode(), encoding="utf-8")

    async def close(self):
        self.closed = True


async def _browser_text(answer, url):
    http = web.StoreClient()
    http.browser = browser = _FakeBrowser(answer)
    try:
        return await web.get_text(http, url, web.STORES["noon"]), browser
    finally:
        await http.aclose()
        assert browser.closed


async def test_store_pages_go_through_the_chrome_like_session():
    page = "https://www.noon.com/egypt-en/x/N1/p/"
    (final, text), browser = await _browser_text(
        lambda url: (301, "", "/egypt-en/x/N1/p/?lang=en") if url == page else (200, "<h1>ok</h1>", None), page)
    assert (final, text) == ("https://www.noon.com/egypt-en/x/N1/p/?lang=en", "<h1>ok</h1>")
    assert browser.seen == [page, final]


@pytest.mark.parametrize("answer, reason, message", [
    (lambda url: TimeoutError("Operation timed out after 30001 milliseconds"), "fetch_failed",
     "www.noon.com did not answer (TimeoutError: Operation timed out after 30001 milliseconds)."),
    (lambda url: (403, "<html>Access Denied</html>", None), "store_blocked", "www.noon.com refused the request (HTTP 403)."),
    (lambda url: (500, "", None), "fetch_failed", "www.noon.com answered HTTP 500."),
    (lambda url: (302, "", "https://169.254.169.254/latest/"), "unsupported_url", "This link leads outside Amazon, Noon and Jumia."),
])
async def test_store_failures_say_exactly_what_happened(answer, reason, message, caplog):
    with pytest.raises(ImportProblem) as problem:
        await _browser_text(answer, "https://www.noon.com/egypt-en/x/N1/p/")
    assert (problem.value.reason, problem.value.message) == (reason, message)
    if reason != "unsupported_url":
        assert "product import: https://www.noon.com/egypt-en/x/N1/p/" in caplog.text  # and the server log says it too


async def test_a_real_import_uses_chrome_s_fingerprint(monkeypatch):
    monkeypatch.setattr(web, "TRANSPORT", None)
    async with web.client() as http:
        assert web.BrowserSession is not None and isinstance(http.browser, web.BrowserSession)
    assert http.browser is None  # closed with the import


# ---- "Send to AI Warehouse": the person's browser fetches the pages, the same readers run on them ----------------------

CAPTCHA = "<html><form action='/errors/validateCaptcha'>Type the characters you see in this image</form></html>"


def _amazon_answer(item, blocked_without_cookies=()):
    """What the person's browser gets for a page the import asks for (the fixtures above, by ASIN and language)."""
    path = re.sub(r"^https://www\.amazon\.eg", "", item["url"]).split("?")[0]
    asin = re.search(r"/dp/([A-Z0-9]{10})", path).group(1)
    key = f"/-/{'ar' if path.startswith('/-/ar/') else 'en'}/dp/{asin}"
    if key in blocked_without_cookies and not item["cookies"]:
        return 200, CAPTCHA
    return (200, AMAZON[key]) if key in AMAZON else (404, "")


async def _through_browser(url, answer, rounds=6):
    """Run the import as the app does: send what the browser has, fetch what is still needed, until done."""
    pages, asked = {}, []
    for _ in range(rounds):
        result = await product_import.import_captured(url, pages)
        if "need" not in result:
            return result, asked
        assert result["need"]
        for item in result["need"]:
            asked.append(item)
            status, text = answer(item)
            pages[item["key"]] = {"status": status, "text": text, "cookies": item["cookies"]}
    raise AssertionError("the import kept asking for pages")


async def test_browser_import_of_amazon_matches_the_server_import(stores):
    url = "https://www.amazon.eg/-/en/Lingerie/dp/B0H8QVNW89/ref=sr_1_1?crid=X&th=1"
    from_server = await product_import.import_listing(url)
    from_browser, asked = await _through_browser(url, _amazon_answer)
    assert [(item["url"], item["cookies"]) for item in asked] == [
        ("https://www.amazon.eg/-/en/dp/B0H8QVNW89?th=1&psc=1", False),  # round 1: the product page
        ("https://www.amazon.eg/-/ar/dp/B0H8QVNW89?th=1&psc=1", False),  # round 2: its Arabic page and the other colour
        ("https://www.amazon.eg/-/en/dp/B0H8QVNW90?th=1&psc=1", False),
    ]
    for field in ("name", "name_ar", "brand", "description_en", "description_ar", "photos", "videos", "skipped"):
        assert from_browser[field] == from_server[field], field
    assert [(v["sku"], v["color_name"], v["color_hex"], v["price"], v["quantity"]) for v in from_browser["variants"]] == [
        (v["sku"], v["color_name"], v["color_hex"], v["price"], v["quantity"]) for v in from_server["variants"]]


async def test_a_page_refused_without_cookies_is_fetched_again_with_them(stores):
    answer = lambda item: _amazon_answer(item, blocked_without_cookies={"/-/en/dp/B0H8QVNW89"})  # noqa: E731
    result, asked = await _through_browser("https://www.amazon.eg/dp/B0H8QVNW89", answer)
    first = [(item["cookies"]) for item in asked if "B0H8QVNW89" in item["url"] and "/-/en/" in item["url"]]
    assert first == [False, True] and result["name"] == "Lingerie Storage Box with 24 Compartments"


async def test_a_robot_check_even_in_the_persons_browser_is_reported(stores):
    with pytest.raises(ImportProblem) as problem:
        await _through_browser("https://www.amazon.eg/dp/B0H8QVNW89", lambda item: (200, CAPTCHA))
    assert problem.value.reason == "browser_blocked"


async def test_browser_import_of_noon_asks_for_the_catalogue_in_each_language(stores):
    url = "https://www.noon.com/egypt-en/iphone-17-mist-blue/N70386260V/p/?o=fe026a2b935e413b"

    def answer(item):
        locale = item["headers"].get("x-locale")
        if "/_svc/catalog/api/v3/u/" not in item["url"]:
            return 404, ""
        product = NOON_AR if locale == "ar-eg" else (NOON_BLACK if "N70386261V" in item["url"] else NOON_PRODUCT)
        return 200, json.dumps({"product": product})

    result, asked = await _through_browser(url, answer)
    assert {item["headers"]["x-locale"] for item in asked} == {"en-eg", "ar-eg"}
    assert not any("/egypt-en/" in item["url"] for item in asked)  # the catalogue answered: no page needed
    assert [(v["sku"], v["price"], v["quantity"]) for v in result["variants"]] == [
        ("N70386260V-1", "89800.00", 1), ("N70386261V-1", "80000.00", 4), ("N70386261V-2", "88500.00", 0)]
    assert result["name_ar"].startswith("ابل ايفون")


def _bundle(url, pages=(), gz=True):
    raw = json.dumps({"url": url, "pages": list(pages)}).encode()
    return ("pages.json.gz", gzip.compress(raw) if gz else raw, "application/gzip" if gz else "application/json")


@needs_db
async def test_pages_endpoint_runs_the_rounds_and_creates_only_the_dealer(api):
    url = "https://www.amazon.eg/dp/B0H8QVNW89"
    pages: list[dict] = []
    for _ in range(5):
        response = await api.client.post("/api/v1/product-import/pages", files={"bundle": _bundle(url, pages)})
        assert response.status_code == 200, response.text
        data = response.json()
        if "need" not in data:
            break
        for item in data["need"]:
            status, text = _amazon_answer(item)
            pages.append({"key": item["key"], "status": status, "text": text, "cookies": item["cookies"]})
    assert data["name"] == "Lingerie Storage Box with 24 Compartments" and len(data["variants"]) == 2
    assert data["merchant"]["name"] == "Amazon" and data["merchant"]["merchant_type"] == "dealer"
    plain = await api.client.post("/api/v1/product-import/pages", files={"bundle": _bundle(url, pages, gz=False)})
    assert plain.status_code == 200 and plain.json()["name"] == data["name"]  # a browser that cannot compress
    big = [{**page, "text": page["text"] + "<!--" + "x" * 3_000_000 + "-->"} for page in pages]  # real pages are megabytes
    large = await api.client.post("/api/v1/product-import/pages", files={"bundle": _bundle(url, big, gz=False)})
    assert large.status_code == 200 and large.json()["name"] == data["name"], large.text[:300]
    bad = await api.client.post("/api/v1/product-import/pages", files={"bundle": ("x.gz", b"\x1f\x8bnot gzip", "application/gzip")})
    assert bad.status_code == 422
    elsewhere = await api.client.post("/api/v1/product-import/pages", files={"bundle": _bundle("https://example.com/item/1")})
    assert elsewhere.status_code == 422 and elsewhere.json()["detail"]["reason"] == "unsupported_url"


# ---------------------------------------------------------------------------------------------------- quantities
def test_amazon_quantity_from_the_availability_line_else_the_quantity_list():
    from app.services.product_import import amazon

    assert amazon.quantity('<div id="availability"><span class="a-color-price">Only 1 left in stock - order soon.</span></div>') == 1
    assert amazon.quantity('<div id="availability"><span>Currently unavailable.</span></div>') == 0
    in_stock = ('<div id="availability"><span class="a-color-success">In Stock</span></div>'
                '<select name="quantity" autocomplete="off" id="quantity" class="a-native-dropdown">'
                + "".join(f'<option value="{n}">{n}</option>' for n in range(1, 8)) + "</select>")
    assert amazon.quantity(in_stock) == 7  # "In Stock" only: the largest choice of Quantity
    assert amazon.quantity('<div id="availability"><span>In Stock</span></div>') is None  # nothing says how many
    assert amazon.quantity('<div id="availability">متبقي 3 فقط - اطلبه الآن.</div>') == 3


def test_noon_quantity_from_the_linked_offer():
    from app.services.product_import import noon

    variant = {"offers": [{"offer_code": "aaa", "stock": 9}, {"offer_code": "fe026a2b935e413b", "stock": 1}]}
    assert noon.stock_of(noon.offer_of(variant, "fe026a2b935e413b")) == 1  # the seller the link shows (?o=)
    assert noon.stock_of(noon.offer_of(variant, None)) == 9
    assert noon.stock_of({"stock": "3"}) == 3
    assert noon.stock_of({"stock_text": "Only 2 left in stock"}) == 2
    assert noon.stock_of({"is_buyable": False}) == 0
    assert noon.stock_of({"price": 10}) is None
    page = '<html><head><meta property="og:title" content="iPhone 17"></head><body><div><svg></svg><span>Only 1 left in stock</span></div></body></html>'
    assert noon._from_meta(page)["variants"][0]["offers"][0]["stock"] == 1


def test_jumia_quantity_even_with_an_icon_inside_the_line():
    from app.services.product_import import jumia

    assert jumia.quantity('<p class="-df -i-ctr -fs12 -fc-red"><svg viewBox="0 0 24 24"><use href="#i-alert"></use></svg>4 units left</p>') == 4
    assert jumia.quantity('<p class="-fs12">Out of stock</p>') == 0
    assert jumia.quantity('<div><span>متبقي 5 قطع</span></div>') == 5
    assert jumia.quantity('<p>Free delivery to 6th of October</p>') is None
    assert jumia.simple_stock({"stock": 6}) == 6 and jumia.simple_stock({"isBuyable": False}) == 0 and jumia.simple_stock({}) is None


def test_amazon_variant_gallery_keeps_every_photo():
    """Each variant's page has its own gallery: all of its photos are imported (either quote style of Amazon's data)."""
    from app.services.product_import import amazon

    names = [f"PHOTO{n}" for n in range(6)]
    gallery = json.dumps([{"hiRes": f"{IMG}{name}._AC_SL1500_.jpg", "large": f"{IMG}{name}.jpg"} for name in names])
    for quote in ("'", '"'):
        page = f"<script>P.register('ImageBlockATF', function() {{ var data = {{ {quote}colorImages{quote}: {{ {quote}initial{quote}: {gallery} }} }}; }});</script>"
        assert amazon.photos(page) == [f"{IMG}{name}._AC_SL1500_.jpg" for name in names]
    without_hires = json.dumps([{"hiRes": None, "large": f"{IMG}{name}.jpg"} for name in names])
    assert len(amazon.photos(f"<script>var data = {{'colorImages': {{'initial': {without_hires}}}}};</script>")) == 6
    block = "<script>P.register('ImageBlockATF', function(){ return {" + ",".join(f'"large":"{IMG}{name}.jpg"' for name in names) + "}; });</script>"
    assert len(amazon.photos(block)) == 6  # no gallery list: every large photo of the image block


def test_category_skips_home_and_the_product_itself():
    from app.services.product_import.web import category_from, json_ld_breadcrumbs

    assert category_from(["Home", "Electronics", "Cable Protectors", "Cute Cable Protector"], "Cute Cable Protector") == "Cable Protectors"
    assert category_from(["الرئيسية"], None) is None
    page = '<script type="application/ld+json">{"@type":"BreadcrumbList","itemListElement":[{"position":2,"name":"Toys"},{"position":1,"name":"Home"}]}</script>'
    assert json_ld_breadcrumbs(page) == ["Home", "Toys"]


async def test_pages_and_photos_load_at_the_same_time(monkeypatch):
    """The Arabic page loads with the English one, then with the variants' pages; every photo starts downloading as the
    import answers, and the browser's requests (and the colour swatches) share those downloads instead of repeating them."""
    seen: list[str] = []
    answer, busy = _handler(seen), {"pages": 0, "most_pages": 0}

    async def slow(request: httpx.Request) -> httpx.Response:
        page = request.url.host == "www.amazon.eg"
        busy["pages"] += page
        busy["most_pages"] = max(busy["most_pages"], busy["pages"])
        try:
            await asyncio.sleep(0.05)  # a store that takes a moment: requests overlap only when they are made together
            return answer(request)
        finally:
            busy["pages"] -= page

    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(slow))
    data = await product_import.import_listing("https://www.amazon.eg/dp/B0H8QVNW89")
    assert busy["most_pages"] >= 2  # English and Arabic together, then the Arabic page and the variants' pages
    assert len(data["variants"]) == 2 and data["name_ar"]
    photos = list(dict.fromkeys(url for variant in data["variants"] for url in variant["photos"]))
    got = await asyncio.gather(*(product_import.fetch_photo(url) for url in photos))  # what the browser asks for
    assert all(kind == "image/jpeg" for _, kind in got)
    assert all(seen.count(url) == 1 for url in photos)  # each photo downloaded once from the store
    await product_import.close_media()


def test_one_photo_at_two_sizes_is_imported_once():
    """Amazon lists each photo under two addresses ("hiRes" …_SL1500_ and "large" …_AC_): it was imported twice. Now each
    photo comes once, where it first appears, at its largest size; the same for Jumia's sizes."""
    from app.services.product_import import amazon, jumia
    from app.services.product_import.listing import photo_key, unique_photos

    ids = [f"71Photo{n}" for n in range(7)]
    pairs = ",".join(f'{{"hiRes":"{IMG}{i}._AC_SL1500_.jpg","thumb":"{IMG}{i}._AC_US40_.jpg","large":"{IMG}{i}._AC_.jpg"}}' for i in ids)
    block = f"<script>P.when('A').register('ImageBlockATF', function(A){{ var data = {{ 'x': [{pairs}] }}; }});</script>"
    assert amazon.photos(block) == [f"{IMG}{i}._AC_SL1500_.jpg" for i in ids]
    gallery = json.dumps([{"hiRes": None, "large": f"{IMG}{i}._AC_.jpg"} for i in ids] + [{"hiRes": f"{IMG}{ids[0]}._AC_SL1500_.jpg"}])
    assert amazon.photos(f"<script>var data = {{'colorImages': {{'initial': {gallery}}}}};</script>") == (
        [f"{IMG}{ids[0]}._AC_SL1500_.jpg"] + [f"{IMG}{i}._AC_.jpg" for i in ids[1:]])  # the bigger copy, in the first place
    assert photo_key(f"{IMG}71abc._AC_SX679_.jpg") == photo_key(f"{IMG}71abc.jpg") != photo_key(f"{IMG}81abc._AC_SX679_.jpg")
    small, big = (f"https://eg.jumia.is/unsafe/fit-in/{size}/filters:fill(white)/product/50/1/1.jpg?4" for size in ("300x300", "680x680"))
    assert unique_photos([small, big, "https://f.nooncdn.com/p/a.jpg?w=1", "https://f.nooncdn.com/p/a.jpg?w=2"]) == [big, "https://f.nooncdn.com/p/a.jpg?w=1"]
    page = f'<div id="imgs"><img data-src="{small}"><img data-src="{big}"></div>'
    assert jumia.photos(page, {}, {}) == [big]


def _scene(seed: int, size: int = 1500, colour=(20, 20, 20), shift: int = 0, quality: int = 90) -> bytes:
    """A store-like photo: a room and a pair of leggings; the same seed is the same photo, at any size or quality."""
    import random

    from PIL import Image, ImageDraw, ImageFilter

    pick = random.Random(seed)
    image = Image.new("RGB", (1000, 1000), (245, 243, 240))
    draw = ImageDraw.Draw(image)
    for _ in range(6):
        x, y = pick.randint(0, 900), pick.randint(0, 900)
        draw.rectangle([x, y, x + pick.randint(80, 300), y + pick.randint(80, 300)], fill=tuple(pick.randint(120, 230) for _ in range(3)))
    draw.polygon([(380 + shift, 150), (620 + shift, 150), (600 + shift, 900), (520 + shift, 900), (500 + shift, 400),
                  (480 + shift, 900), (400 + shift, 900)], fill=colour)
    out = io.BytesIO()
    image.filter(ImageFilter.GaussianBlur(2)).resize((size, size)).save(out, "JPEG", quality=quality)
    return out.getvalue()


async def test_one_photo_under_two_image_ids_is_imported_once(monkeypatch):
    """Amazon lists a photo's big copy and its smaller one under different image ids (…/I/71Big._AC_SL1500_.jpg and
    …/I/41Small._AC_.jpg): the addresses cannot tell, so the downloaded pictures are compared. A copy becomes the photo's
    biggest copy, once, in its first place; a similar photo (the model moved) stays; and a variant's photo in another
    colour is never merged with another variant's."""
    from app.services.product_import.listing import ImportedVariant, Listing

    photos = {
        "71Yoga._AC_SL1500_.jpg": _scene(1), "41Yoga._AC_.jpg": _scene(1, size=500, quality=70),
        "71Sofa._AC_SL1500_.jpg": _scene(2), "41Sofa._AC_.jpg": _scene(2, size=679, quality=80),
        "71Moved._AC_SL1500_.jpg": _scene(2, shift=50), "71Brown._AC_SL1500_.jpg": _scene(1, colour=(110, 60, 30)),
        "41BrownSmall._AC_.jpg": _scene(1, size=500, colour=(110, 60, 30)),
    }

    def serve(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=photos[request.url.path.rsplit("/", 1)[1]], headers={"content-type": "image/jpeg"})

    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(serve))
    listing = Listing(source="amazon", url="https://www.amazon.eg/dp/B0FR5B2", name="Leggings")
    listing.photos = [IMG + "41Yoga._AC_.jpg", IMG + "71Yoga._AC_SL1500_.jpg", IMG + "71Sofa._AC_SL1500_.jpg"]  # the product's gallery
    listing.variants = [
        ImportedVariant(sku="B0FR5B2", color_name="Black", photos=[IMG + name for name in (
            "41Yoga._AC_.jpg", "71Yoga._AC_SL1500_.jpg", "71Sofa._AC_SL1500_.jpg", "41Sofa._AC_.jpg", "71Moved._AC_SL1500_.jpg")]),
        ImportedVariant(sku="B0FR4Z7", color_name="Brown", photos=[IMG + "71Brown._AC_SL1500_.jpg", IMG + "41BrownSmall._AC_.jpg"]),
    ]
    data = await product_import.finished(listing)
    black, brown = data["variants"]
    assert black["photos"] == [IMG + "71Yoga._AC_SL1500_.jpg", IMG + "71Sofa._AC_SL1500_.jpg", IMG + "71Moved._AC_SL1500_.jpg"]
    assert brown["photos"] == [IMG + "71Brown._AC_SL1500_.jpg"]  # its own copies merged; never with the black one
    assert data["photos"] == [IMG + "71Yoga._AC_SL1500_.jpg", IMG + "71Sofa._AC_SL1500_.jpg"]  # its own copies, once
    await product_import.close_media()


async def test_each_amazon_variant_keeps_its_own_colours_photos(monkeypatch):
    """A Brown link (Amazon's variant data lists Black first; the swatches show Brown first): Brown is the first tab, every
    variant has only its own page's photos (Brown's gallery is not added to another tab), and a variant whose page fails
    gets no other colour's photos (it is flagged to add some)."""
    brown, black, pink = "B0FR4Z7BRN", "B0FR5B2BLK", "B0FR5PINKX"
    galleries = {brown: [f"brown{n}" for n in range(6)], black: [f"black{n}" for n in range(6)]}

    def page(asin: str) -> str:
        images = json.dumps([{"hiRes": f"{IMG}{name}._AC_SL1500_.jpg", "large": f"{IMG}{name}x._AC_.jpg"} for name in galleries[asin]])
        twister = {"dimensionValuesDisplayData": {black: ["Black"], brown: ["Brown"], pink: ["Pink"]}, "dimensions": ["color_name"],
                   "variationValues": {"color_name": ["Brown", "Black", "Pink"]}, "colorImages": {}}
        return f"""<html><body><span id="productTitle">MIZA Women's Bubble Texture Leggings</span>
<span class="a-price priceToPay"><span class="a-offscreen">EGP170.10</span></span>
<div id="availability"><span>In Stock</span></div>
<script>P.when('A').register("ImageBlockATF", function(A){{ var data = {{ 'colorImages': {{ 'initial': {images} }} }}; }});</script>
<div id="twister_feature_div"><ul><li data-asin="{brown}">Brown</li><li data-defaultasin="{black}">Black</li><li data-asin="{pink}">Pink</li></ul></div>
<script>P.register("twister-js-init-dpx-data", function() {{ var dataToReturn = {json.dumps(twister)}; return dataToReturn; }});</script>
</body></html>"""

    seen: list[str] = []
    photos = _handler(seen)

    def store(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "m.media-amazon.com":
            return photos(request)
        code = path.rstrip("/").rsplit("/", 1)[-1]
        if "/en/" in path and code in galleries:
            return httpx.Response(200, text=page(code), headers={"content-type": "text/html"})
        return httpx.Response(503)  # the Arabic pages and Pink's page fail

    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(store))
    data = await product_import.import_listing(f"https://www.amazon.eg/dp/{brown}")
    assert [variant["sku"] for variant in data["variants"]] == [brown, black, pink]  # as the swatches show them
    by_sku = {variant["sku"]: variant["photos"] for variant in data["variants"]}
    assert by_sku[brown] == [f"{IMG}brown{n}._AC_SL1500_.jpg" for n in range(6)]
    assert by_sku[black] == [f"{IMG}black{n}._AC_SL1500_.jpg" for n in range(6)]  # none of Brown's
    assert by_sku[pink] == []  # its page failed: no other colour's photos
    assert data["photos"] == by_sku[brown]  # the product's gallery is the linked colour's
    await product_import.close_media()


def test_a_variant_without_photos_takes_its_own_colours_only():
    from app.services.product_import import complete
    from app.services.product_import.listing import ImportedVariant, Listing

    listing = Listing(source="noon", url="https://www.noon.com/x", photos=["https://f.nooncdn.com/p/blue1.jpg"])
    listing.variants = [
        ImportedVariant(sku="B-S", color_name="Blue", photos=["https://f.nooncdn.com/p/blue1.jpg"]),
        ImportedVariant(sku="B-M", color_name="blue"),  # another size of Blue: Blue's photos
        ImportedVariant(sku="R-S", color_name="Red"),  # another colour: nothing
    ]
    complete(listing)
    assert [variant.photos for variant in listing.variants] == [["https://f.nooncdn.com/p/blue1.jpg"]] * 2 + [[]]
    single = Listing(source="jumia", url="https://www.jumia.com.eg/x", photos=["https://eg.jumia.is/p/1.jpg"])
    single.variants = [ImportedVariant(sku="J1", color_name="Silver")]
    complete(single)
    assert single.variants[0].photos == ["https://eg.jumia.is/p/1.jpg"]  # one variant: the product's photos are its own


def test_finding_an_element_by_id_or_class_quickly_finds_the_same_element():
    """by_id / by_class try only the tags around the id or class name (a megabyte page has thousands of tags): the
    element found is the one the plain search over every tag finds, in every case below."""
    import random

    from app.services.product_import.web import by_class, by_id, element

    def plain_id(page, id_):
        return element(page, rf"""\bid\s*=\s*["']{re.escape(id_)}["']""")

    def plain_class(page, name, start=0):
        return element(page, rf"""\bclass\s*=\s*["'](?:[^"']*\s)?{re.escape(name)}(?:\s[^"']*)?["']""", start)

    pages = [
        '<div id="productTitle">Box</div>',
        '<DIV ID="PRODUCTTITLE"><span>Upper</span></DIV>',  # case ignored, like the plain search
        '<span data-x="id=\'productTitle\'">no</span><h1 id="productTitle">yes</h1>',  # the name inside another value
        '<p>productTitle in text</p><b>productTitle</b><span id="productTitle">third</span>',
        '<div title="a<b" id="productTitle">a "<" inside an attribute</div>',
        '<div title="a>b" id="productTitle">a ">" inside an attribute</div>',
        '<img id="productTitle" src="x.jpg"><div id="productTitle">void first</div>',
        '<div class="a po-color b"><span>Colour</span><span>Red</span></div><div class="po-color">second</div>',
        '<div class="po-colorful">not this</div><div class="x po-color">this</div>',
        '<div id="other">nothing here</div>',
        '<div id="productTitleX">longer id</div><div id="productTitle">exact</div>',
        '<İ id="x"><div id="productTitle">a letter that lowers into two</div>',
        "",
    ]
    for page in pages:
        assert by_id(page, "productTitle") == plain_id(page, "productTitle"), page
        for start in (0, 5, 30):
            assert by_class(page, "po-color", start) == plain_class(page, "po-color", start), (page, start)
    rnd = random.Random(11)
    parts = ['<div id="productTitle">', '<div class="a po-color">', "</div>", "<span>", "</span>", 'id="productTitle"',
             "<", ">", '"', "productTitle", "po-color", "<img id='productTitle'>", " ", "x", "İ", "<DIV ID='PRODUCTTITLE'>"]
    for _ in range(1500):  # and over random markup
        page = "".join(rnd.choice(parts) for _ in range(rnd.randint(1, 18)))
        assert by_id(page, "productTitle") == plain_id(page, "productTitle"), page
        start = rnd.randint(0, 20)
        assert by_class(page, "po-color", start) == plain_class(page, "po-color", start), (page, start)


def test_galleries_are_found_where_the_plain_search_finds_them():
    from app.services.product_import import amazon

    pages = ["", "colorImages", "'colorImages': {'initial': [1]}", 'x "colorImages" : { "initial" : [2]} y "colorImages":{"initial":[3]}',
             "\"colorImages': {'initial': []}", "colorImages'colorImages': {'initial': [4]}", "'colorImages\" : {\"initial\": []}"]
    for page in pages:
        assert [m.span() for m in amazon._galleries(page)] == [m.span() for m in amazon._GALLERY.finditer(page)], page


# ---- a variant's colour is a colour; its other choices are its label, size or style ----------------------------------

def _items_page(asin: str, *, dimension: str, values: dict, colour_row: str, lang: str = "en") -> str:
    """An Amazon page whose variants differ by ``dimension`` ("number_of_items" …), its colour only in its details."""
    page = _amazon_page(asin, title="Bottle Cleaning Brush", price="120.00", availability="In Stock", gallery=[f"brush-{asin}"], lang=lang)
    page = re.sub(r'"dimensionValuesDisplayData" : \{.*?\}, "dimensions" : \["color_name"\]',
                  f'"dimensionValuesDisplayData" : {json.dumps(values)}, "dimensions" : {json.dumps([dimension] if isinstance(dimension, str) else dimension)}', page)
    return page.replace('<table><tr class="a-spacing-small po-brand">', colour_row + '<table><tr class="a-spacing-small po-brand">')


def _serve(monkeypatch, pages: dict[str, str]):
    fallback = _handler([])

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path in pages:
            return httpx.Response(200, text=pages[request.url.path], headers={"content-type": "text/html"})
        return fallback(request)

    monkeypatch.setattr(web, "TRANSPORT", httpx.MockTransport(handle))


PO_WHITE = ('<table id="productOverview_feature_div"><tr class="a-spacing-small po-color"><td class="a-span3"><span class="a-size-base '
            'a-text-bold">Color</span></td><td class="a-span9"><span class="a-size-base po-break-word">White</span></td></tr></table>')


def test_the_details_table_gives_a_value_from_its_cells():
    from app.services.product_import import amazon

    assert amazon.overview(PO_WHITE, "po-color") == "White"  # a row of two cells (it read nothing before)
    bullets = '<div id="detailBullets_feature_div"><ul><li><span class="a-list-item"><span class="a-text-bold">Colour \u200f : \u200e</span><span>Sky Blue</span></span></li></ul></div>'
    assert amazon.detail(bullets, "Colour", "Color") == "Sky Blue"
    tech = '<table id="productDetails_techSpec_section_1"><tr><th> Colour </th><td> ‎Mist Blue </td></tr></table>'
    assert amazon.colour_of(tech) == "Mist Blue"
    assert amazon.colour_of('<table id="prodDetails"><tr><th>Colour</th><td>2</td></tr></table>') is None  # not a colour


def test_a_colour_name_is_a_colours_name():
    from app.services.product_import.colors import is_colour_name

    for colour in ("White", "Mist Blue", "أبيض", "Off-White", "Rose Gold", "Black 2"):
        assert is_colour_name(colour), colour
    for label in ("1", "2", "#3", " 12 ", "Pack of 2", "Style 4", "", None, "—", "2 x"):
        assert not is_colour_name(label), label


def test_a_choice_that_is_not_a_colour_is_the_variants_label_and_its_colour_comes_from_its_details(monkeypatch):
    """Amazon's "Number of Items: 1 / 2": the variants are labelled 1 and 2, their colour is what their details say."""
    values = {"B0HBXDYPG1": ["1"], "B0HBXDYPGJ": ["2"]}
    pages = {f"/-/en/dp/{asin}": _items_page(asin, dimension="number_of_items", values=values, colour_row=PO_WHITE) for asin in values}
    _serve(monkeypatch, pages)
    found = asyncio.run(product_import.import_listing("https://www.amazon.eg/dp/B0HBXDYPGJ"))
    variants = {variant["sku"]: variant for variant in found["variants"]}
    for asin, label in (("B0HBXDYPG1", "1"), ("B0HBXDYPGJ", "2")):
        assert variants[asin]["color_name"] == "White" and variants[asin]["label"] == label, variants[asin]
        assert variants[asin]["color_hex"] == "#FFFFFF"  # named from "White", not from a number
    # The same where a store puts the number in its colour choice: the number is the label.
    pages = {f"/-/en/dp/{asin}": _items_page(asin, dimension="color_name", values=values, colour_row=PO_WHITE) for asin in values}
    _serve(monkeypatch, pages)
    found = asyncio.run(product_import.import_listing("https://www.amazon.eg/dp/B0HBXDYPGJ"))
    assert {(variant["color_name"], variant["label"]) for variant in found["variants"]} == {("White", "1"), ("White", "2")}


def test_size_and_style_choices_fill_size_and_style(monkeypatch):
    values = {"B0SIZE0001": ["Blue", "XL", "Classic"], "B0SIZE0002": ["Blue", "L", "Classic"]}
    pages = {f"/-/en/dp/{asin}": _items_page(asin, dimension=["color_name", "size_name", "style_name"], values=values, colour_row="")
             for asin in values}
    _serve(monkeypatch, pages)
    found = asyncio.run(product_import.import_listing("https://www.amazon.eg/dp/B0SIZE0001"))
    assert sorted((v["color_name"], v["size"], v["style"], v["label"]) for v in found["variants"]) == [
        ("Blue", "L", "Classic", None), ("Blue", "XL", "Classic", None)]


def test_the_store_import_draft_keeps_the_colour_alone():
    from app.services.store_import import drafts

    data = drafts.draft_from({"source": "amazon", "variants": [
        {"sku": "A1", "color_name": "White", "label": "2", "size": "XL", "style": "Classic", "options": "2", "photos": []},
        {"sku": "A2", "color_name": None, "label": "1", "options": "1", "photos": []},
    ]}, auto_confirm=False)
    first, second = data["variants"]
    assert (first["color_name"], first["label"], first["size"], first["style"]) == ("White", "2", "XL", "Classic")
    assert (second["color_name"], second["label"]) == ("", "1")  # no colour: the person picks one (the picker names it)
