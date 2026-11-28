from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from app.ai.providers.cloudflare import CloudflareVisionProvider


async def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python scripts/smoke_cloudflare_vision.py /path/to/product-image.jpg", file=sys.stderr)
        return 2

    image_path = Path(sys.argv[1]).expanduser().resolve()
    if not image_path.is_file():
        print(f"Image file not found: {image_path}", file=sys.stderr)
        return 2

    try:
        result = await CloudflareVisionProvider().describe(image_path)
    except Exception as exc:
        # Provider exceptions are sanitized by the adapter; credentials are never printed.
        print(f"Cloudflare vision smoke test failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({
        "status": "ok",
        "subject": result.get("subject"),
        "description_ar": result.get("description_ar"),
        "description_en": result.get("description_en"),
        "primary_color_name": result.get("primary_color_name"),
        "primary_color_hex": result.get("primary_color_hex"),
        "primary_color_confidence": result.get("primary_color_confidence"),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
