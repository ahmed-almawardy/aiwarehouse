"""Add store: import every product of a store page (Amazon seller results, a Noon store) for one dealer.

drafts.py  the editable draft of a store product, matched to what AI Warehouse has, and its checks (red / yellow)
runner.py  reading the store step by step, from our server (background job) or from the person's browser
saving.py  Confirm (and Auto-confirm): creating and updating the products, with New / Updated marks
"""
from __future__ import annotations

from pathlib import Path

from app.models.entities import StoreImport, StoreImportItem
from app.services.storage import public_media_url

from . import drafts
from .runner import next_target, photo_folder

TABS = ("attention", "new", "updated", "unchanged", "skipped", "saved")


def photo_src(store_import_id, photo: dict) -> str:
    """Where the preview shows a photo: its kept copy, else the store's own address."""
    if photo.get("file"):
        path: Path = photo_folder(store_import_id) / photo["file"]
        return public_media_url(path)
    return photo.get("url") or ""


def item_tab(item: StoreImportItem) -> str:
    if item.status == "skipped":
        return "skipped"
    if item.status == "saved":
        return "saved"
    if item.data.get("include", True) and drafts.state_of(item.data) != "ready":
        return "attention"
    return item.outcome or "new"


def item_row(item: StoreImportItem) -> dict:
    """One product in the preview's list."""
    data = item.data or {}
    product = data.get("product") or {}
    variants = data.get("variants") or []
    first = next((photo for variant in variants for photo in variant.get("photos") or []), None)
    check = data.get("check") or {}
    return {
        "id": str(item.id), "position": item.position, "status": item.status, "outcome": item.outcome, "tab": item_tab(item),
        "state": drafts.state_of(data) if item.status == "ready" else None, "include": data.get("include", True),
        "name": product.get("name") or "", "name_ar": product.get("name_ar") or "", "brand": product.get("brand") or "",
        "photo": photo_src(item.store_import_id, first) if first else None,
        "variants_count": len(variants), "variants_included": sum(1 for variant in variants if variant.get("include", True)),
        "errors": len(check.get("errors") or {}), "missing": len(check.get("missing") or []),
        "source_url": item.source_url, "error_reason": item.error_reason, "error_message": item.error_message,
        "product_id": str(item.product_id) if item.product_id else data.get("product_id"),
    }


def item_detail(item: StoreImportItem) -> dict:
    """Everything the preview edits for one product, with the changes it makes to a product AI Warehouse has."""
    data = item.data or {}
    variants = []
    for variant in data.get("variants") or []:
        # An import drafted before a field existed (the label) gets it empty: every field is text on the preview.
        variants.append({**{field: "" for field in drafts.VARIANT_FIELDS}, **variant,
                         "photos": [{**photo, "src": photo_src(item.store_import_id, photo)} for photo in variant.get("photos") or []]})
    return {
        **item_row(item), "product": data.get("product") or {}, "variants": variants, "current": data.get("current"),
        "changes": drafts.changes(data) if data.get("variants") is not None and data.get("product") else None,
        "check": data.get("check") or {"errors": {}, "missing": []}, "notes": data.get("notes") or [], "source": data.get("source"),
    }


def import_summary(store_import: StoreImport, items: list[StoreImportItem] | None = None, *, with_items: bool = True) -> dict:
    items = list(store_import.items) if items is None else items
    visible = [item for item in items if item.status != "removed"]
    counts = {tab: 0 for tab in TABS}
    for item in visible:
        counts[item_tab(item)] += 1
    state = store_import.state or {}
    target = next_target(state)
    to_save = [item for item in visible if item.status == "ready" and item.data.get("include", True)]
    return {
        "id": str(store_import.id), "status": store_import.status, "urls": store_import.urls, "auto_confirm": store_import.auto_confirm,
        "error": store_import.error, "created_at": store_import.created_at.isoformat() if store_import.created_at else None,
        "finished_at": store_import.finished_at.isoformat() if store_import.finished_at else None,
        "saved_at": store_import.saved_at.isoformat() if store_import.saved_at else None,
        "merchant": {"id": str(store_import.merchant_id), "name": store_import.merchant.name if store_import.merchant else None},
        "progress": {"pages": state.get("pages", 0), "found": len(state.get("queued") or []), "read": state.get("read", 0),
                     "capped": bool(state.get("capped")), "failed_pages": len(state.get("failed_pages") or []),
                     "step": target["kind"] if target else None,
                     # Waiting for a reader to start (the worker, or the API when the worker does not take it).
                     "starting": store_import.status == "running" and (state.get("lease") or {}).get("by") == "pending"},
        "counts": counts, "total": len(visible),
        # Confirm: something to save, and nothing to save is red or yellow.
        "can_confirm": store_import.status == "ready" and bool(to_save) and all(drafts.state_of(item.data) == "ready" for item in to_save),
        "to_save": len(to_save),
        # Photos our server could not download: the preview page asks the person's browser for them.
        "photos_missing": list(dict.fromkeys(
            photo["url"] for item in visible if item.status == "ready"
            for variant in item.data.get("variants") or [] for photo in variant.get("photos") or []
            if not photo.get("file") and str(photo.get("url", "")).startswith("https://")))[:300],
        **({"items": [item_row(item) for item in visible]} if with_items else {}),
    }
