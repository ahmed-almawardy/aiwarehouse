"""Store-page kernels for the product importer (Cython-compiled when built, see package docstring).

Amazon, Noon and Jumia pages are megabytes of HTML with large JSON blobs (Amazon's variant table and galleries, Jumia's
``window.__STORE__``, Noon's ``__NEXT_DATA__``). Finding where such a blob ends is a character-by-character scan, and
collecting photo addresses must drop repeats; both run here, typed in ``store_pages.pxd``. So does finding a word in a
page with the case of its letters ignored (``find_ci``: where an id or a class name appears), which Python's regex
does about ten times slower.
"""
from __future__ import annotations

import re

try:
    import cython
    COMPILED = cython.compiled  # True in the compiled module, False when this source runs as Python
except ImportError:  # Cython is not installed: this source runs as Python
    COMPILED = False


def find_ci(text, needle, start):
    """Index of the first ``needle`` in ``text`` at or after ``start``, ASCII letters compared with their case ignored
    (other characters exactly); -1 when it is not there. As Python (not compiled), a regex does the same, faster
    than this loop would."""
    start = max(start, 0)
    if not COMPILED:
        found = re.compile(re.escape(needle), re.IGNORECASE | re.ASCII).search(text, start)
        return found.start() if found else -1
    length = len(text)
    size = len(needle)
    if size == 0:
        return start if start <= length else -1
    first = ord(needle[0])
    if 65 <= first <= 90:
        first += 32
    last = length - size
    index = start
    while index <= last:
        code = ord(text[index])
        if 65 <= code <= 90:
            code += 32
        if code == first:
            offset = 1
            while offset < size:
                code = ord(text[index + offset])
                if 65 <= code <= 90:
                    code += 32
                wanted = ord(needle[offset])
                if 65 <= wanted <= 90:
                    wanted += 32
                if code != wanted:
                    break
                offset += 1
            if offset == size:
                return index
        index += 1
    return -1


def json_end(text, start, limit):
    """Index just past the JSON object or array that opens at ``start`` (strings and escapes respected), or -1 when
    ``start`` does not open one or it does not close within ``limit`` characters."""
    length = len(text)
    if start < 0 or start >= length:
        return -1
    opener = text[start]
    if opener != "{" and opener != "[":
        return -1
    end = min(length, start + limit)
    depth = 0
    quote = False
    escaped = False
    index = start
    while index < end:
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quote = False
        elif char == '"':
            quote = True
        elif char == "{" or char == "[":
            depth += 1
        elif char == "}" or char == "]":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return -1


def unique_values(values, limit):
    """Non-empty values in order, without repeats, at most ``limit`` of them (``limit`` < 0: all)."""
    seen = set()
    found = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            found.append(value)
            if 0 <= limit <= len(found):
                break
    return found


def picture_distance(first, second):
    """How far apart two small grey pictures (bytes of equal length, one byte a pixel) are: the sum of the pixel
    differences. Same photo at two sizes: small; two different photos: large."""
    total = 0
    length = min(len(first), len(second))
    for index in range(length):
        total += abs(first[index] - second[index])
    return total
