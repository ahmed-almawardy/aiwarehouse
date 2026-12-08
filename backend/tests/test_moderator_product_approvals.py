from pathlib import Path

from app.core.permissions import database_agent_capabilities, database_write_tool_names
from app.models import ProductCreationRequest, User
from app.services.product_approvals import _approval_images


def test_moderator_cannot_bypass_approval_with_database_create_tool():
    assert database_agent_capabilities("moderator")["create_products"] is False
    assert database_write_tool_names("moderator") == {"update_product"}


def test_superadmin_and_approval_schema_are_registered_in_orm():
    assert "is_superadmin" in User.__table__.columns
    assert User.__table__.c.is_superadmin.nullable is False
    assert ProductCreationRequest.__tablename__ == "product_creation_requests"
    expected = {
        "moderator_user_id", "conversation_id", "source_message_id", "product_id",
        "status", "product_name", "description", "description_data", "price",
        "quantity", "color_name", "color_hex", "currency", "source_image_path",
        "generated_images", "reviewer_user_id", "rejection_reason", "created_at", "decided_at",
    }
    assert expected.issubset(set(ProductCreationRequest.__table__.columns.keys()))


def test_approval_image_payload_requires_three_existing_distinct_variants(tmp_path, monkeypatch):
    import app.services.product_approvals as approvals

    monkeypatch.setattr(approvals, "public_media_url", lambda path: "/media/" + path.name)
    paths = []
    for name in ("studio.png", "lifestyle.png", "editorial.png"):
        path = tmp_path / name
        path.write_bytes(b"image")
        paths.append({"variant": path.stem, "path": str(path)})

    payload = _approval_images(paths)
    assert [item["variant"] for item in payload] == ["studio", "lifestyle", "editorial"]
    assert all(item["url"].startswith("/media/") for item in payload)

    try:
        _approval_images(paths[:2])
    except ValueError as error:
        assert "three generated images" in str(error)
    else:
        raise AssertionError("Approval request must reject incomplete generated image sets")


def test_approval_endpoints_and_atomic_moderator_decisions_are_wired():
    root = Path(__file__).parents[1]
    admin_api = (root / "app" / "api" / "admin.py").read_text(encoding="utf-8")
    chat_api = (root / "app" / "api" / "chat.py").read_text(encoding="utf-8")
    service = (root / "app" / "services" / "product_approvals.py").read_text(encoding="utf-8")
    assert 'Depends(require_superadmin)' in admin_api
    assert '@router.post("/product-approvals/{approval_id}/confirm")' in admin_api
    assert '@router.post("/product-approvals/{approval_id}/decline")' in admin_api
    assert '"[Not Applicable]"' in admin_api
    assert "product.approval_approved" in admin_api
    assert "product.approval_rejected" in admin_api
    assert 'User.is_superadmin.is_(True)' in service
    assert '"product_approval_pending"' in chat_api
    assert "submit_product_creation_request" in chat_api


def test_alembic_revisions_add_approval_schema_and_keep_product_notifications_suppressed():
    versions = Path(__file__).parents[1] / "alembic" / "versions"
    approval_source = (versions / "20261122_0002_moderator_product_approvals.py").read_text(encoding="utf-8")
    trigger_source = (versions / "20261122_0004_product_audit_triggers.py").read_text(encoding="utf-8")
    assert 'revision = "20261122_0002"' in approval_source
    assert 'down_revision = "20261122_0001"' in approval_source
    assert '"product_creation_requests"' in approval_source
    assert "is_superadmin" in approval_source
    assert "app.suppress_product_notifications" in trigger_source
    assert "CREATE TRIGGER trg_aiwarehouse_product_notifications" in trigger_source


def test_submit_request_notifies_every_superadmin_with_full_draft_payload(tmp_path, monkeypatch):
    import asyncio
    from decimal import Decimal
    from uuid import uuid4

    import app.services.product_approvals as approvals

    uploads = tmp_path / "uploads"
    uploads.mkdir()
    original = uploads / "original.jpg"
    original.write_bytes(b"original")
    generated = []
    for variant in ("studio", "lifestyle", "editorial"):
        path = tmp_path / f"{variant}.png"
        path.write_bytes(variant.encode())
        generated.append({"variant": variant, "path": str(path)})

    monkeypatch.setattr(type(approvals.settings), "uploads_dir", property(lambda _self: uploads))
    monkeypatch.setattr(
        approvals, "_approval_images",
        lambda items: [{"variant": item["variant"], "url": f"/media/{item['variant']}.png"} for item in items],
    )

    class Result:
        def __init__(self, values):
            self.values = values
        def all(self):
            return self.values

    class FakeDB:
        def __init__(self, superadmins):
            self.superadmins = superadmins
            self.added = []
        async def scalars(self, _query):
            return Result(self.superadmins)
        def add(self, item):
            self.added.append(item)
        async def flush(self):
            for item in self.added:
                if isinstance(item, ProductCreationRequest) and item.id is None:
                    item.id = uuid4()

    moderator = User(id=uuid4(), email="moderator@example.com", role="moderator")
    superadmins = [
        User(id=uuid4(), email="admin-one@example.com", role="admin", is_superadmin=True),
        User(id=uuid4(), email="admin-two@example.com", role="admin", is_superadmin=True),
    ]
    db = FakeDB(superadmins)
    description = "الوصف بالعربية:\nوصف منتج واضح\n\nEnglish description:\nA clear product description"
    data = {
        "subject": "Ceramic mug", "description_ar": "كوب سيراميك",
        "description_en": "Ceramic mug", "objects": ["mug"],
        "generation_prompt": "Preserve the mug shape",
    }
    request = asyncio.run(approvals.submit_product_creation_request(
        db,
        moderator=moderator,
        conversation_id=uuid4(),
        source_message_id=uuid4(),
        draft={
            "product_name": "Ceramic mug", "description": description,
            "description_data": data, "source_image_path": str(original),
            "generated_images": generated, "price": "129.90", "quantity": 12,
            "color_name": "White", "color_hex": "#FFFFFF", "currency": "EGP",
        },
    ))

    assert request is not None and request.status == "pending"
    notifications = [item for item in db.added if item.__class__.__name__ == "AdminNotification"]
    assert len(notifications) == 2
    assert {item.recipient_user_id for item in notifications} == {user.id for user in superadmins}
    for notification in notifications:
        assert notification.event_type == "product.approval_requested"
        assert notification.resource_id == request.id
        assert notification.payload["description"] == description
        assert notification.payload["description_data"] == data
        assert len(notification.payload["generated_images"]) == 3
        assert notification.payload["original_image_url"].endswith(f"/{request.id}/source-image")
    assert request.price == Decimal("129.90")
