"""orjson (C/Rust) serialisation for the hottest responses.

Output is the same JSON the standard encoder produces: compact separators, UTF-8 text kept as-is,
and non-string dict keys written as strings (OPT_NON_STR_KEYS, like json.dumps).
"""
from __future__ import annotations

from typing import Any

import orjson
from starlette.responses import Response

_OPTIONS = orjson.OPT_NON_STR_KEYS


def dumps_text(content: Any) -> str:
    """JSON text for WebSocket frames (replacement for json.dumps in send_json)."""
    return orjson.dumps(content, option=_OPTIONS).decode()


def json_response(content: Any, status_code: int = 200) -> Response:
    """Return already JSON-native data (str/int/float/bool/None/list/dict) without FastAPI's
    recursive jsonable_encoder pass, which dominates the cost of large payloads."""
    return Response(orjson.dumps(content, option=_OPTIONS), status_code=status_code, media_type="application/json")
