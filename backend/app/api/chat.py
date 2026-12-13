import logging
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.services.digits import latin_digits
from app.agents.state import AgentContext

# from app.api.dependencies import get_current_user
from app.api.dependencies import require_chatbot_access
from app.core.config import settings
from app.core.permissions import can_edit_chat_messages
from app.db.session import get_db
from app.models.entities import ChatMessage, Conversation, ProductCreationRequest, User, UserMemorySetting
from app.services.product_approvals import submit_product_creation_request
from app.services.product_activity_reports import parse_activity_report_request
from app.services.product_command_rules import is_explicit_product_update_request
from app.services.unstock_command import is_sell_command_text
from app.services.storage import save_upload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["Chat"])


def _iso(value):
    return value.isoformat() if value else None


def _message_view(message: ChatMessage) -> dict:
    return {
        "id": str(message.id),
        "role": message.role,
        "content": message.content,
        "mode": message.mode,
        "barcode": message.barcode,
        "created_at": _iso(message.created_at),
        "attachment_url": f"/api/v1/chat/attachments/{message.id}" if message.attachment_path else None,
        "attachment_name": message.attachment_filename,
        "response": message.response_json,
        "error": message.error,
    }


def _conversation_view(conversation: Conversation, *, include_messages: bool = False) -> dict:
    result = {
        "id": str(conversation.id),
        "title": conversation.title,
        "created_at": _iso(conversation.created_at),
        "updated_at": _iso(conversation.updated_at),
    }
    if include_messages:
        result["messages"] = [_message_view(message) for message in conversation.messages]
    return result


@router.get("/conversations")
async def list_conversations(
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_chatbot_access),
):
    limit = max(1, min(limit, 100))
    rows = (await db.scalars(
        select(Conversation)
        .where(Conversation.owner_user_id == user.id)
        .order_by(desc(Conversation.updated_at))
        .limit(limit)
    )).all()
    items = []
    for row in rows:
        last_message = await db.scalar(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == row.id)
            .order_by(desc(ChatMessage.created_at))
            .limit(1)
        )
        items.append({**_conversation_view(row), "preview": last_message.content[:180] if last_message else None})
    return {"items": items}


@router.post("/conversations", status_code=201)
async def create_conversation(
    payload: dict,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_chatbot_access),
):
    title = str(payload.get("title") or "New conversation").strip()[:160] or "New conversation"
    conversation = Conversation(owner_user_id=user.id, title=title)
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return {"conversation": _conversation_view(conversation)}


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_chatbot_access),
):
    conversation = await db.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.owner_user_id == user.id)
        .options(selectinload(Conversation.messages))
    )
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"conversation": _conversation_view(conversation, include_messages=True)}


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_chatbot_access),
):
    conversation = await db.scalar(select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.owner_user_id == user.id,
    ).with_for_update())
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    # Keep the chat thread alive until a superadmin has decided the pending
    # request; the decision must be appended to this same moderator chat.
    pending_approval_id = await db.scalar(select(ProductCreationRequest.id).where(
        ProductCreationRequest.conversation_id == conversation.id,
        ProductCreationRequest.status == "pending",
    ).limit(1))
    if pending_approval_id is not None:
        raise HTTPException(
            status_code=409,
            detail="This conversation has a product approval request awaiting review and cannot be deleted yet.",
        )
    await db.delete(conversation)
    await db.commit()
    checkpointer = getattr(request.app.state, "checkpointer", None)
    if checkpointer is not None and hasattr(checkpointer, "adelete_thread"):
        await checkpointer.adelete_thread(str(conversation_id))
    return None


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: UUID,
    request: Request,
    message: str = Form(""),
    mode: str = Form("image"),
    barcode: str | None = Form(None),
    file: UploadFile | None = File(None),
    message_id: UUID | None = Form(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_chatbot_access),
):
    if mode not in {"image", "barcode", "database"}:
        raise HTTPException(status_code=422, detail="mode must be image, barcode, or database")
    if message_id is not None and is_sell_command_text(message):
        # Regenerate/Edit replays the turn, and replaying a sale would remove the stock a second time.
        raise HTTPException(
            status_code=409,
            detail="A sale cannot be regenerated or edited because that would sell the stock again. Send a new sell message instead.",
        )
    # Product activity reports are text-only chat actions. Route them through
    # the database/report agent even if the user currently has Photo search selected.
    try:
        is_report_request, _report_period = parse_activity_report_request(message)
    except ValueError:
        is_report_request = True
    is_product_update_request = is_explicit_product_update_request(
        message, default_currency=settings.product_currency
    )
    if (is_report_request or is_product_update_request) and file is None and not barcode:
        # Text-only catalog mutations (restock, stock/quantity and price changes)
        # should work from the composer's default Photo Search tab. Uploaded image
        # and barcode flows retain their explicit matching pipeline.
        mode = "database"
    if not message.strip() and not barcode and file is None and message_id is None:
        raise HTTPException(status_code=422, detail="Provide a message, barcode, or image attachment")
    if mode == "barcode" and not barcode and file is None and message_id is None:
        raise HTTPException(status_code=422, detail="Enter a barcode or attach a barcode photo")
    if mode == "database" and not message.strip():
        raise HTTPException(status_code=422, detail="Enter a database question or requested change")

    conversation = await db.scalar(select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.owner_user_id == user.id,
    ))
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    existing_message = None
    if message_id is not None:
        # Regeneration/editing rewrites the selected user turn and removes all
        # subsequent turns. This is deliberately restricted to Admin/Dev.
        if not can_edit_chat_messages(user.role):
            raise HTTPException(status_code=403, detail="Only Admin and Dev users may edit or resend chat messages.")
        existing_message = await db.scalar(select(ChatMessage).where(
            ChatMessage.id == message_id,
            ChatMessage.conversation_id == conversation.id,
            ChatMessage.role == "user",
        ))
        if existing_message is None:
            raise HTTPException(status_code=404, detail="User message not found")

    has_existing_attachment = bool(existing_message and existing_message.attachment_path and file is None)
    if not message.strip() and not barcode and file is None and not has_existing_attachment:
        raise HTTPException(status_code=422, detail="Provide a message, barcode, or image attachment")
    if mode == "barcode" and not barcode and file is None and not has_existing_attachment:
        raise HTTPException(status_code=422, detail="Enter a barcode or attach a barcode photo")

    # The product agent can ask for mandatory price/quantity after describing an
    # unmatched product and generating its three images. Permit a text-only
    # follow-up only inside the same owned conversation and only while the last
    # assistant result explicitly has the pending-creation type. An edited
    # historical image turn can reuse its original protected attachment.
    if mode == "image" and file is None and not has_existing_attachment:
        recent_messages = (await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation.id)
            .order_by(desc(ChatMessage.created_at))
            .limit(50)
        )).all()
        pending = False
        for previous_message in recent_messages:
            response_type = (
                previous_message.response_json.get("type")
                if isinstance(previous_message.response_json, dict)
                else None
            )
            if previous_message.role == "user" and previous_message.attachment_path:
                # A newer uploaded photo starts a new search and invalidates an
                # older staged product request.
                break
            if previous_message.role == "assistant" and response_type in {
                "product_created", "product_approval_pending", "creation_cancelled"
            }:
                break
            if previous_message.role == "assistant" and response_type == "product_creation_pending":
                pending = True
                break
        if not pending:
            raise HTTPException(
                status_code=422,
                detail="Attach a product image, or reply to the pending product-creation question in this conversation.",
            )
        if not message.strip():
            raise HTTPException(status_code=422, detail="Enter the requested product price and quantity.")

    attachment_path = Path(existing_message.attachment_path) if has_existing_attachment else None
    attachment_filename = existing_message.attachment_filename if existing_message else None
    if file is not None:
        attachment_path = await save_upload(file, private=True)
        attachment_filename = Path(file.filename or "attachment.jpg").name[:255]

    user_content = message.strip() or (f"Find barcode {barcode}" if barcode else "Search this image")
    if existing_message is not None:
        ordered_messages = (await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation.id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        )).all()
        target_index = next((index for index, item in enumerate(ordered_messages) if item.id == existing_message.id), None)
        if target_index is None:
            raise HTTPException(status_code=404, detail="User message not found")
        # Delete the assistant answer and every later message so the new answer
        # replaces the previous branch instead of appearing after stale output.
        for later_message in ordered_messages[target_index + 1:]:
            await db.delete(later_message)

        # A text-only image-mode turn can be the user's price/quantity reply to
        # a staged product. In that case the LangGraph checkpoint holds the
        # generated assets, so preserve it and clear only values that were
        # missing before the selected user turn. Other modes/attached images
        # explicitly reset pending_product below.
        pending_product_override = None
        if mode == "image" and not has_existing_attachment:
            previous_assistant = next(
                (item for item in reversed(ordered_messages[:target_index]) if item.role == "assistant"),
                None,
            )
            previous_result = previous_assistant.response_json if previous_assistant else None
            if isinstance(previous_result, dict) and previous_result.get("type") == "product_creation_pending":
                try:
                    graph = request.app.state.product_graph
                    snapshot = await graph.aget_state({"configurable": {"thread_id": str(conversation.id)}})
                    pending_product_override = dict((snapshot.values or {}).get("pending_product") or {})
                    missing_fields = previous_result.get("missing_fields") or []
                    for field_name in missing_fields:
                        if field_name in {"price", "quantity"}:
                            pending_product_override[field_name] = None
                except Exception:
                    # The graph's existing checkpoint is still retained; a
                    # failure to inspect it must not destroy the staged draft.
                    pending_product_override = None
        else:
            pending_product_override = None

        user_message = existing_message
        user_message.content = user_content
        user_message.mode = mode
        user_message.barcode = barcode.strip() if barcode else None
        user_message.response_json = None
        user_message.error = False
        user_message.created_at = datetime.now(timezone.utc)
        if file is not None:
            user_message.attachment_path = str(attachment_path) if attachment_path else None
            user_message.attachment_filename = attachment_filename
        await db.commit()
    else:
        pending_product_override = None
        user_message = ChatMessage(
            conversation_id=conversation.id,
            role="user",
            content=user_content,
            mode=mode,
            barcode=barcode.strip() if barcode else None,
            attachment_path=str(attachment_path) if attachment_path else None,
            attachment_filename=attachment_filename,
        )
        db.add(user_message)
        await db.commit()
    await db.refresh(user_message)

    conversation_id_value = str(conversation.id)

    memory_setting = await db.get(UserMemorySetting, user.id)
    memory_enabled = bool(memory_setting.enabled) if memory_setting else False

    try:
        graph = request.app.state.product_graph
        # Include a small transcript window for natural continuity. LangGraph's
        # PostgreSQL checkpointer separately persists state for this thread.
        previous = (await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation.id)
            .order_by(desc(ChatMessage.created_at))
            .limit(20)
        )).all()
        chat_context = [
            {"role": item.role, "content": item.content}
            for item in reversed(previous)
        ]

        initial_state = {
            "request_id": str(user_message.id),
            "mode": mode,
            "message": user_message.content,
            "barcode": barcode.strip() if barcode else None,
            "image_path": str(attachment_path) if attachment_path else None,
            # Only an image-mode text reply may continue a pending draft. A new
            # upload or a different mode invalidates it.
            **({"pending_product": None} if attachment_path or mode != "image" else {}),
            "chat_context": chat_context,
            # LangGraph checkpoints persist unspecified state fields. Reset all
            # per-turn outputs so a new search cannot leak a prior match/result.
            "candidates": [],
            "memory_context": [],
            "decoded_barcode": None,
            "matched_product_id": None,
            "product_update_result": None,
            "verification": None,
            "description": None,
            "generated_images": [],
            "result": {},
            "approval_draft": None,
            "assistant_text": "",
            "error": None,
        }
        if pending_product_override is not None:
            initial_state["pending_product"] = pending_product_override
        result_state = await graph.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": conversation_id_value}},
            context=AgentContext(
                user_id=str(user.id),
                memory_enabled=memory_enabled,
                user_role=user.role or "normal",
            ),
        )
        result = result_state.get("result", {"type": "not_found"})
        assistant_text = result_state.get("assistant_text", "طلبك اتنفذ.")

        # Moderator-created products are never inserted directly. Persist the
        # AI-generated data as an approval request and notify every superadmin.
        if result.get("type") == "product_approval_ready" and user.role == "moderator":
            approval_draft = result_state.get("approval_draft") or {}
            try:
                approval = await submit_product_creation_request(
                    db,
                    moderator=user,
                    conversation_id=conversation.id,
                    source_message_id=user_message.id,
                    draft=approval_draft,
                )
            except (ValueError, KeyError, TypeError) as approval_error:
                approval = None
                unavailable_message = (
                    "Your product draft could not be submitted for approval: "
                    + str(approval_error)
                )
            else:
                unavailable_message = (
                    "Your product draft is ready, but no superadmin account is configured yet. "
                    "Please contact a Dev user to assign an Admin as superadmin. No product was created."
                )

            if approval is None:
                result = {
                    "type": "product_approval_unavailable",
                    "catalog_saved": False,
                    "message": unavailable_message,
                    "images": result.get("images") or [],
                }
                assistant_text = unavailable_message
            else:
                assistant_text = (
                    f'Your request to create "{approval.product_name}" has been sent to the superadmins. '
                    "The product will be added to the database only after approval."
                )
                result = {
                    "type": "product_approval_pending",
                    "approval_id": str(approval.id),
                    "approval_status": "pending",
                    "product_name": approval.product_name,
                    "images": result.get("images") or [],
                    "catalog_saved": False,
                    "message": assistant_text,
                }

        assistant_message = ChatMessage(
            conversation_id=conversation.id,
            role="assistant",
            content=latin_digits(assistant_text),
            response_json=result,
        )
        db.add(assistant_message)
        if conversation.title == "New conversation":
            conversation.title = (user_message.content[:64] or "Product search")
        conversation.updated_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(user_message)
        await db.refresh(assistant_message)
        await db.refresh(conversation)
        return {
            "conversation": _conversation_view(conversation),
            "user_message": _message_view(user_message),
            "assistant_message": _message_view(assistant_message),
            "result": result,
        }
    except Exception as exc:
        logger.exception("Chat request failed")
        await db.rollback()
        # Keep an error message visible without exposing internal exception details.
        failed_assistant = ChatMessage(
            conversation_id=UUID(conversation_id_value),
            role="assistant",
            content="معرفناش نكمّل طلبك. جرّب تاني أو كلّم مسؤول النظام.",
            error=True,
        )
        db.add(failed_assistant)
        await db.commit()
        raise HTTPException(status_code=502, detail="معرفناش ننفذ طلب المساعد. اتأكد من إعدادات النماذج والخدمات وجرّب تاني.") from exc


@router.get("/attachments/{message_id}")
async def get_attachment(
    message_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_chatbot_access),
):
    row = await db.scalar(
        select(ChatMessage)
        .join(Conversation)
        .where(
            ChatMessage.id == message_id,
            Conversation.owner_user_id == user.id,
            ChatMessage.attachment_path.is_not(None),
        )
    )
    if not row or not row.attachment_path:
        raise HTTPException(status_code=404, detail="Attachment not found")
    path = Path(row.attachment_path).resolve()
    if not path.is_file() or settings.uploads_dir.resolve() not in path.parents:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return FileResponse(path, filename=row.attachment_filename or "attachment.jpg")
