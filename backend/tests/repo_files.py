"""Read repository files for contract tests; skip (not fail) when an optional asset is not in this checkout.

Deployment assets such as .github/workflows, deploy.sh or backend/.env.example are not part of every
bundle of the project. Their contract tests run when the files exist and are reported as skipped otherwise.
"""
from pathlib import Path

import pytest


def read_or_skip(path: Path) -> str:
    if not path.is_file():
        pytest.skip(f"{path.name} is not part of this checkout")
    return path.read_text(encoding="utf-8")
