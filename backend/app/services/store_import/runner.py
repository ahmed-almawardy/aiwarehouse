"""Reading a store, one step at a time: a store page (its product links, and the next page), then each product with
all its variants. A step reads pages from our server (the background job, ``run``) or from the person's browser
(``browser_step``, when the store refuses our server); both apply it the same way, so an import switches between them
and goes on where it stopped. ``StoreImport.state``::

    {"listings": [store page urls still to read], "products": [product urls still to read], "queued": [their keys],
     "known": [variant SKUs read so far], "pages": n, "read": n, "capped": bool,
     "lease": {"by": reader | "pending", "until": unix time}}

The store pages are read one after another (each gives the next); the products then ``PRODUCTS_AT_ONCE`` at a time.
The reader on our server holds a *lease* it renews while it works. When no reader holds one (the job was never picked
up: no worker, an old worker, a busy one; or the reader died), ``restart_if_stalled`` starts it again in the API, and
it goes on where it stopped. A worker's run stops after ``WORKER_BUDGET`` and queues the rest (the worker's time limit).

A product that cannot be read is kept as a "skipped" item with the reason, and the import goes on. Each product's photos
are downloaded and kept with the import (``photo_folder``); one our server cannot get stays without a file, for the
person's browser to send (``save_photo``).
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import re
import time
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from PIL import Image, ImageOps
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entities import StoreImport, StoreImportItem
from app.services.product_import import (
    ImportProblem,
    fetch_photo,
    import_captured,
    import_listing,
)
from app.services.product_import.stores import (
    MAX_STORE_PAGES,
    MAX_STORE_PRODUCTS,
    StorePage,
    read_store_page,
)
from app.services.product_import.web import CapturedPages, client

from . import drafts

logger = logging.getLogger("app.store_import")
#: The store refuses our server, or cannot be reached from it: the person's browser reads the pages instead.
BROWSER_REASONS = {"store_blocked", "fetch_failed"}
PHOTOS_AT_ONCE = 6
#: Products read at the same time from our server (each is several pages: the product, its colours, its photos).
PRODUCTS_AT_ONCE = 4
#: A reader renews its lease every HEARTBEAT seconds; one not renewed for LEASE seconds is gone.
LEASE_SECONDS = 90
HEARTBEAT_SECONDS = 20
#: How long a new import waits for the worker before the API reads it itself.
START_WAIT_SECONDS = 20
#: A worker's run stops after this and queues the rest (the worker kills a job at 15 minutes).
WORKER_BUDGET = 10 * 60
#: The person's browser reads this many products at the same time ("lanes"); a lane's claim on a product lapses after
#: CLAIM_SECONDS (a closed tab), and another lane takes it.
BROWSER_LANES = 3
CLAIM_SECONDS = 180
_ASIN = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})", re.I)
_NOON_SKU = re.compile(r"/([A-Z0-9]{8,})/p/?$")


def new_state(urls: list[str]) -> dict:
    return {"listings": list(urls), "products": [], "queued": [], "known": [], "pages": 0, "read": 0, "capped": False,
            "lease": pending_lease(START_WAIT_SECONDS)}


def pending_lease(seconds: float) -> dict:
    """Held for a reader that is starting: no other one is started meanwhile."""
    return {"by": "pending", "until": time.time() + seconds}


def lease_live(state: dict) -> bool:
    return float((state.get("lease") or {}).get("until") or 0) > time.time()


def product_key(url: str) -> str:
    """The store's id of a product link (Amazon's ASIN, Noon's SKU): one product listed twice is read once."""
    found = _ASIN.search(url) or _NOON_SKU.search(url.split("?", 1)[0])
    return (found.group(1) if found else url).lower()


def next_target(state: dict) -> dict | None:
    """What to read next: the store pages first (every product is then known, for the progress), then the products."""
    if state.get("listings"):
        return {"kind": "listing", "url": state["listings"][0]}
    if state.get("products"):
        return {"kind": "product", "url": state["products"][0]}
    return None


def apply_listing(state: dict, page: StorePage) -> None:
    state["listings"].pop(0)
    state["pages"] = state.get("pages", 0) + 1
    added = 0
    for link in page.links:
        key = product_key(link)
        if key in state["queued"] or key in state["known"]:
            continue
        if len(state["queued"]) >= MAX_STORE_PRODUCTS:
            state["capped"] = True
            break
        state["queued"].append(key)
        state["products"].append(link)
        added += 1
    # The next page, while this one brought new products (a store that repeats its last page stops here).
    if page.next_url and added and state["pages"] < MAX_STORE_PAGES and not state["capped"]:
        state["listings"].insert(0, page.next_url)


# ---- photos ---------------------------------------------------------------------------------------------------------

def photo_folder(import_id) -> Path:
    return settings.media_dir / "store-imports" / str(import_id)


def photo_name(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:24] + ".jpg"


def _keep(body: bytes, path: Path) -> None:
    """Check and re-encode one photo (like every uploaded photo) into the import's folder."""
    with Image.open(io.BytesIO(body)) as image:
        image.verify()
    with Image.open(io.BytesIO(body)) as image:
        picture = ImageOps.exif_transpose(image).convert("RGB")
        if picture.width * picture.height > 40_000_000:
            raise ValueError("The photo is too large.")
        path.parent.mkdir(parents=True, exist_ok=True)
        picture.save(path, format="JPEG", quality=92)


async def keep_photo(import_id, url: str, body: bytes) -> str:
    """Keep a photo's bytes (from our server or the person's browser); its file name in the import's folder."""
    path = photo_folder(import_id) / photo_name(url)
    await asyncio.to_thread(_keep, body, path)
    return path.name


async def download_photos(import_id, data: dict) -> None:
    """Download every photo of a draft that has no file yet (several at a time); one that fails stays without a file."""
    urls = list(dict.fromkeys(photo["url"] for variant in data["variants"] for photo in variant["photos"] if not photo.get("file")))
    limiter = asyncio.Semaphore(PHOTOS_AT_ONCE)
    files: dict[str, str] = {}

    async def one(url: str) -> None:
        async with limiter:
            existing = photo_folder(import_id) / photo_name(url)
            if existing.is_file():
                files[url] = existing.name
                return
            try:
                body, _type = await fetch_photo(url)
                files[url] = await keep_photo(import_id, url, body)
            except Exception as error:  # noqa: BLE001 - a photo that cannot be had is left for the browser
                logger.info("store import %s: photo %s not downloaded: %s", import_id, url, error)

    await asyncio.gather(*(one(url) for url in urls))
    for variant in data["variants"]:
        for photo in variant["photos"]:
            photo["file"] = photo.get("file") or files.get(photo["url"])


# ---- applying a step ------------------------------------------------------------------------------------------------

async def add_item(db: AsyncSession, store_import: StoreImport, url: str, result: dict | ImportProblem) -> StoreImportItem | None:
    """The product read (or why it could not be): a new item, unless all its variants were read already."""
    state = store_import.state
    # The store's order (products are read several at once, and finish in any order).
    key = product_key(url)
    position = state["queued"].index(key) if key in (state.get("queued") or []) else int(
        await db.scalar(select(func.count(StoreImportItem.id)).where(StoreImportItem.store_import_id == store_import.id)) or 0)
    if isinstance(result, ImportProblem):
        item = StoreImportItem(store_import_id=store_import.id, position=position, source_url=url, status="skipped",
                               data={}, error_reason=result.reason, error_message=result.message[:500])
        db.add(item)
        return item
    data = drafts.draft_from(result, auto_confirm=store_import.auto_confirm)
    files = result.get("_photo_files") or {}
    for variant in data["variants"]:
        for photo in variant["photos"]:
            photo["file"] = files.get(photo["url"])
    keys = drafts.variant_keys(data)
    if keys and all(key in state["known"] for key in keys):
        return None  # another colour of a product read already (the store lists each colour)
    state["known"] = [*state["known"], *[key for key in keys if key not in state["known"]]]
    await drafts.match(db, data)
    drafts.name_colours(data)
    await drafts.check(db, data)
    item = StoreImportItem(store_import_id=store_import.id, position=position, source_url=url, status="ready",
                           outcome=drafts.outcome(data), data=data)
    db.add(item)
    return item


def _still_to_read(state: dict, target: dict) -> bool:
    """A store page is read in order (the next one); a product, whichever is still to read (several at once)."""
    if target["kind"] == "listing":
        return next_target(state) == target
    return not state.get("listings") and target["url"] in (state.get("products") or [])


def _done_step(store_import: StoreImport, target: dict) -> None:
    state = dict(store_import.state)
    if target["kind"] == "product":
        products = list(state["products"])
        products.remove(target["url"])
        state["products"] = products
        state["read"] = state.get("read", 0) + 1
    store_import.state = state


def finish(store_import: StoreImport) -> None:
    store_import.state = {key: value for key, value in store_import.state.items() if key not in ("lease", "claims")}
    store_import.status = "ready"
    store_import.finished_at = datetime.now(timezone.utc)
    store_import.error = None  # why it went on in the browser is no longer news; only why nothing was found is
    if not store_import.state.get("queued"):  # nothing to read: why
        store_import.error = "no_products" if store_import.state.get("pages", 0) else "store_unreadable"


async def _locked(db: AsyncSession, import_id) -> StoreImport | None:
    return await db.scalar(select(StoreImport).where(StoreImport.id == UUID(str(import_id))).with_for_update())


async def apply_step(db: AsyncSession, import_id, target: dict, outcome: StorePage | dict | ImportProblem) -> str:
    """Apply what one step read (in its own transaction): "next", "browser" (the store refused our server), or "stop"
    (the import was cancelled, or another reader applied this step already)."""
    store_import = await _locked(db, import_id)
    if store_import is None or store_import.status not in ("running", "needs_browser") or not _still_to_read(store_import.state, target):
        await db.rollback()
        return "stop"
    if isinstance(outcome, ImportProblem) and outcome.reason in BROWSER_REASONS and store_import.status == "running":
        store_import.status, store_import.error = "needs_browser", outcome.reason
        await db.commit()
        return "browser"
    state = {key: (list(value) if isinstance(value, list) else value) for key, value in store_import.state.items()}
    if state.get("claims"):  # the browser lane that read this step is free for the next one
        state["claims"] = {url: claim for url, claim in state["claims"].items() if url != target["url"]}
    store_import.state = state
    if target["kind"] == "listing":
        if isinstance(outcome, ImportProblem):
            state["listings"].pop(0)
            state.setdefault("failed_pages", []).append({"url": target["url"], "reason": outcome.reason})
        else:
            apply_listing(state, outcome)
    else:
        await add_item(db, store_import, target["url"], outcome)
        _done_step(store_import, target)
        # Products listed apart that this one brought (another colour of it) are not read again.
        known = set(store_import.state["known"])
        store_import.state = {**store_import.state, "products": [url for url in store_import.state["products"] if product_key(url) not in known]}
    store_import.state = dict(store_import.state)  # a new object: JSONB is saved when the value is replaced
    if next_target(store_import.state) is None:
        finish(store_import)
    await db.commit()
    return "next"


async def read_step(http, target: dict) -> StorePage | dict | ImportProblem:
    """One step from our server: a store page, or a product."""
    try:
        if target["kind"] == "listing":
            return await read_store_page(http, target["url"])
        return await import_listing(target["url"])
    except ImportProblem as problem:
        return problem
    except Exception as error:  # noqa: BLE001 - a page no reader expected: that product is skipped, the import goes on
        logger.warning("store import: %s could not be read: %s", target["url"], error, exc_info=True)
        return ImportProblem("read_failed", f"This page could not be read ({type(error).__name__}).")


# ---- from our server (the background job) ---------------------------------------------------------------------------

async def run(session_factory, import_id, *, budget: float | None = None) -> str:
    """Read the store until it is done ("ready"), the store refuses our server ("browser": the browser takes over), it
    is cancelled, another reader holds it ("busy"), or ``budget`` seconds passed ("continue": queue the rest)."""
    token = uuid4().hex
    claimed, status = await _claim(session_factory, import_id, token)
    if not claimed:
        return status
    lost = asyncio.Event()
    heart = asyncio.create_task(_heartbeat(session_factory, import_id, token, lost))
    try:
        async with client() as http:
            return await _read(session_factory, import_id, http, lost, time.monotonic() + budget if budget else None)
    finally:
        heart.cancel()
        with suppress(asyncio.CancelledError):
            await heart
        if not lost.is_set():
            await _lease(session_factory, import_id, token, release=True)


async def _claim(session_factory, import_id, token: str) -> tuple[bool, str]:
    async with session_factory() as db:
        store_import = await _locked(db, import_id)
        if store_import is None or store_import.status != "running":
            await db.rollback()
            return False, store_import.status if store_import else "gone"
        if lease_live(store_import.state) and store_import.state["lease"].get("by") != "pending":
            await db.rollback()
            return False, "busy"  # another reader is on it
        store_import.state = {**store_import.state, "lease": {"by": token, "until": time.time() + LEASE_SECONDS}}
        await db.commit()
        return True, "running"


async def _lease(session_factory, import_id, token: str, *, release: bool = False) -> bool:
    """Renew (or give back) this reader's lease; False when it is no longer this reader's."""
    async with session_factory() as db:
        store_import = await _locked(db, import_id)
        if store_import is None or (store_import.state.get("lease") or {}).get("by") != token:
            await db.rollback()
            return False
        state = dict(store_import.state)
        if release:
            state.pop("lease", None)
        else:
            state["lease"] = {"by": token, "until": time.time() + LEASE_SECONDS}
        store_import.state = state
        await db.commit()
        return True


async def _heartbeat(session_factory, import_id, token: str, lost: asyncio.Event) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            if not await _lease(session_factory, import_id, token):
                lost.set()  # another reader took over (this one was thought gone): stop
                return
        except Exception as error:  # noqa: BLE001 - the database blinked: try again at the next beat
            logger.warning("store import %s: lease not renewed: %s", import_id, error)


async def _read_product(http, import_id, target: dict, auto: bool) -> StorePage | dict | ImportProblem:
    outcome = await read_step(http, target)
    if isinstance(outcome, dict):
        try:
            outcome = await _with_photos(import_id, outcome, auto)
        except Exception as error:  # noqa: BLE001 - kept without its photos; the browser can send them
            logger.warning("store import %s: photos of %s: %s", import_id, target["url"], error)
    return outcome


async def _read(session_factory, import_id, http, lost: asyncio.Event, deadline: float | None) -> str:
    # Products being read, in the store's order. They are applied in that order (one that finished waits for those
    # before it), so the import is the same as reading them one by one: of two colours of one product listed apart,
    # the first one listed is the product, and the other is dropped as already read.
    flying: dict[asyncio.Task, dict] = {}
    try:
        while True:
            if lost.is_set():
                return "busy"
            async with session_factory() as db:
                store_import = await db.get(StoreImport, UUID(str(import_id)))
                if store_import is None or store_import.status != "running":
                    return store_import.status if store_import else "gone"
                state, auto = store_import.state, store_import.auto_confirm
            target = next_target(state)
            late = deadline is not None and time.monotonic() > deadline
            if target is None and not flying:
                async with session_factory() as db:
                    store_import = await _locked(db, import_id)
                    if store_import is not None and store_import.status == "running":
                        finish(store_import)
                        await db.commit()
                return "ready"
            if late and not flying:
                return "continue"
            if target is not None and target["kind"] == "listing":  # store pages: one after another
                if late:
                    return "continue"
                outcome = await read_step(http, target)
                async with session_factory() as db:
                    answer = await apply_step(db, import_id, target, outcome)
                if answer != "next":
                    return answer
                continue
            if not late:  # products: several at once, a new one as soon as one is done
                reading = {step["url"] for step in flying.values()}
                for url in state.get("products") or []:
                    if len(flying) >= PRODUCTS_AT_ONCE:
                        break
                    if url not in reading:
                        step = {"kind": "product", "url": url}
                        flying[asyncio.create_task(_read_product(http, import_id, step, auto))] = step
            await asyncio.wait({next(iter(flying))})  # the first one listed (the others go on meanwhile)
            while flying and next(iter(flying)).done():
                task = next(iter(flying))
                step = flying.pop(task)
                async with session_factory() as db:
                    answer = await apply_step(db, import_id, step, task.result())
                if answer == "browser":
                    return "browser"
                # "stop" for one product: another colour of a product read already, or the import changed (next turn)
    finally:
        for task in flying:
            task.cancel()
        await asyncio.gather(*flying, return_exceptions=True)


async def restart_if_stalled(session_factory, import_id) -> bool:
    """A running import no reader holds (never picked up, or its reader died): mark it starting; True when the caller
    should start a reader (in the API process)."""
    async with session_factory() as db:
        store_import = await _locked(db, import_id)
        if store_import is None or store_import.status != "running" or lease_live(store_import.state):
            await db.rollback()
            return False
        store_import.state = {**store_import.state, "lease": pending_lease(120)}
        await db.commit()
    logger.warning("store import %s: no reader held it; reading it in the API", import_id)
    return True


async def _with_photos(import_id, result: dict, auto_confirm: bool) -> dict:
    """The product's photos, downloaded now (a draft carries them as {url, file})."""
    draft = drafts.draft_from(result, auto_confirm=auto_confirm)
    await download_photos(import_id, draft)
    files = {photo["url"]: photo["file"] for variant in draft["variants"] for photo in variant["photos"]}
    result = dict(result)
    result["_photo_files"] = files
    return result


# ---- from the person's browser --------------------------------------------------------------------------------------

def _claims(state: dict) -> dict[str, list]:
    """{step url: [lane, until]} of the browser lanes' current steps (lapsed ones left out)."""
    now = time.time()
    return {url: claim for url, claim in (state.get("claims") or {}).items()
            if isinstance(claim, list) and len(claim) == 2 and float(claim[1]) > now}


def _browser_pick(state: dict, target: dict | None, lane: str) -> dict | None:
    """The step a browser lane works on: its own (still to read), else the next one no other lane has; None while the
    only steps left are other lanes' (a store page is read by one lane at a time: it gives the next one)."""
    claims = _claims(state)
    free = lambda url: url not in claims or claims[url][0] == lane
    if target and _still_to_read(state, target) and free(target["url"]):
        return target
    if state.get("listings"):
        step = {"kind": "listing", "url": state["listings"][0]}
        return step if free(step["url"]) else None
    return next(({"kind": "product", "url": url} for url in state.get("products") or [] if free(url)), None)


async def _browser_claim(session_factory, import_id, target: dict | None, lane: str) -> dict:
    """{"step", "auto"} for this lane (claimed), or {"answer"} (done, or wait for the other lanes)."""
    async with session_factory() as db:
        store_import = await _locked(db, import_id)
        if store_import is None:
            await db.rollback()
            return {"answer": {"done": True}}
        if store_import.status == "running":  # the server is reading: the browser is not needed now
            store_import.status = "needs_browser"
        if store_import.status != "needs_browser":
            await db.commit()
            return {"answer": {"done": True}}
        if next_target(store_import.state) is None:
            finish(store_import)
            await db.commit()
            return {"answer": {"done": True}}
        step = _browser_pick(store_import.state, target, lane)
        if step is None:
            await db.commit()
            return {"answer": {"wait": True, "target": None, "need": []}}
        claims = _claims(store_import.state)
        claims[step["url"]] = [lane, time.time() + CLAIM_SECONDS]
        store_import.state = {**store_import.state, "claims": claims}
        auto = store_import.auto_confirm
        await db.commit()
    return {"step": step, "auto": auto}


async def browser_step(session_factory, import_id, target: dict | None, pages: dict[str, dict], lane: str = "") -> dict:
    """One round from a browser lane: the pages it fetched for ``target``. Answers what the lane does next:
    {"target", "need": [...]} (fetch these; after a step is read, the next step's needs come at once), {"wait": True}
    (the other lanes have the steps left: ask again shortly), or {"done": True}."""
    while True:
        claimed = await _browser_claim(session_factory, import_id, target, lane)
        if "answer" in claimed:
            return claimed["answer"]
        current, auto = claimed["step"], claimed["auto"]
        if target != current or not pages:  # a new step (or pages of another one): what it needs first
            first = await _first_need(current)
            if "problem" not in first:
                return first
            # The step fails before needing any page (a link no reader takes): it is skipped like any other, and on.
            async with session_factory() as db:
                await apply_step(db, import_id, current, first["problem"])
            target, pages = None, {}
            continue
        captured = CapturedPages(pages)
        try:
            if current["kind"] == "listing":
                outcome: StorePage | dict | ImportProblem = await read_store_page(captured, current["url"])
            else:
                outcome = await import_captured(current["url"], pages)
                if "need" in outcome:
                    return {"target": current, "need": outcome["need"]}
                outcome = await _with_photos(import_id, outcome, auto)
        except ImportProblem as problem:
            if captured.missing:
                return {"target": current, "need": list(captured.missing.values())[:40]}
            outcome = problem
        async with session_factory() as db:
            await apply_step(db, import_id, current, outcome)
        target, pages = None, {}  # this step is read: the next one


async def _first_need(target: dict) -> dict:
    """The pages a step needs first (asked with no pages at all), or {"problem"} when it fails without needing any."""
    captured = CapturedPages({})
    try:
        if target["kind"] == "listing":
            await read_store_page(captured, target["url"])
        else:
            answer = await import_captured(target["url"], {})
            if "need" in answer:
                return {"target": target, "need": answer["need"]}
    except ImportProblem as problem:
        if not captured.missing and problem.reason != "not_captured":
            return {"problem": problem}
    except Exception as error:  # noqa: BLE001 - a page no reader expected: skipped, like on our server
        logger.warning("store import: %s could not be read from the browser: %s", target["url"], error)
        return {"problem": ImportProblem("read_failed", f"This page could not be read ({type(error).__name__}).")}
    return {"target": target, "need": list(captured.missing.values())[:40]}
