from dataclasses import dataclass
from typing import Any, Literal, TypedDict


@dataclass
class AgentContext:
    user_id: str
    memory_enabled: bool
    user_role: str = "normal"


class AgentState(TypedDict, total=False):
    request_id: str
    mode: Literal["image", "barcode", "database"]
    message: str
    barcode: str | None
    image_path: str | None
    chat_context: list[dict[str, str]]
    memory_context: list[str]
    decoded_barcode: str | None
    candidates: list[dict[str, Any]]
    product_command: dict[str, Any]
    matched_product_id: str | None
    product_update_result: dict[str, Any] | None
    verification: dict[str, Any] | None
    description: dict[str, Any] | None
    photo_attributes: dict[str, Any] | None
    generated_images: list[dict[str, Any]]
    pending_product: dict[str, Any] | None
    approval_draft: dict[str, Any] | None
    result: dict[str, Any]
    assistant_text: str
    error: str | None
