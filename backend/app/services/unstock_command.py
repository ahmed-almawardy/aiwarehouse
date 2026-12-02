"""Sale-intent routing guard only.

Natural-language sale parsing is handled by the configured chat model in
``product_command.parse_product_command``. This module intentionally does not
extract quantities, prices, merchant names, currencies, or colors.
"""
from __future__ import annotations

import re

# Used only to route possible sale intents to the AI parser and to prevent a
# previously executed sale from being replayed by the Edit/Regenerate action.
# No values are extracted by this expression.
_SALE_INTENT = re.compile(
    r"^\s*(?:(?:please|pls|kindly|now|i want to|i need to|i would like to|"
    r"من فضلك|لو سمحت|ممكن|عايز|عاوز|اريد)\s+)*(?:"
    r"sell|sold|unstock|stock[\s-]*out|transfer|move|allocate|"
    r"remove(?:\s+\w+){0,3}\s+stock|deduct(?:\s+\w+){0,3}\s+(?:stock|inventory)|"
    r"بيعلي|بيعها|بيعهم|بيع|بع|ابيع|حوّل|حول|انقل|نقل|صرف|خصم|سحب|"
    r"اخرج|طلع|نقص\s+المخزون)(?!\w)",
    re.IGNORECASE,
)


def is_sell_command_text(message: str) -> bool:
    """Cheap intent guard; the AI model performs all sale-field interpretation."""
    return bool(_SALE_INTENT.search(message or ""))
