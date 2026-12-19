"""Hot-path kernels, compiled with Cython when available.

Each module here is plain Python and is the single source of truth. Its `.pxd` file adds
C types, and `setup_speedups.py` compiles the module into an extension that sits next to it.
Python imports the compiled extension in preference to the `.py` source, so:

* compiled (Docker image, or after `python setup_speedups.py build_ext --inplace`): fast path;
* not compiled (fresh checkout, no compiler): the identical pure-Python code runs.

Safety: if a compiled file is older than its source (someone edited the .py and did not rebuild),
the source is loaded instead, so a stale build can never change behaviour. Set
AIWAREHOUSE_PURE_PYTHON=1 to force the pure-Python code (debugging).
`tests/test_speedups.py` checks that compiled and pure-Python results are identical.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import warnings
from importlib import import_module
from pathlib import Path

KERNELS = ("stock_aggregation", "text", "accounting", "store_pages")
_HERE = Path(__file__).resolve().parent


def _load_source_instead(name: str) -> None:
    full_name = f"{__name__}.{name}"
    spec = importlib.util.spec_from_file_location(full_name, _HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)


def _choose_implementations() -> None:
    force_pure = os.environ.get("AIWAREHOUSE_PURE_PYTHON", "").strip().lower() in {"1", "true", "yes"}
    for name in KERNELS:
        built = [_HERE / f"{name}{suffix}" for suffix in importlib.machinery.EXTENSION_SUFFIXES]
        built = [path for path in built if path.exists()]
        if not built:
            continue  # nothing compiled: the normal import already uses the .py source
        sources = [path for path in (_HERE / f"{name}.py", _HERE / f"{name}.pxd") if path.exists()]
        stale = max(path.stat().st_mtime for path in sources) > min(path.stat().st_mtime for path in built)
        if stale:
            warnings.warn(f"app.speedups.{name}: compiled file is older than its source; using the source. "
                          "Rebuild with: python setup_speedups.py build_ext --inplace", RuntimeWarning, stacklevel=2)
        if stale or force_pure:
            _load_source_instead(name)


_choose_implementations()


def compiled_status() -> dict[str, bool]:
    """Which kernels are running as compiled extensions (for health checks and logs)."""
    status: dict[str, bool] = {}
    for name in KERNELS:
        module = import_module(f"{__name__}.{name}")
        status[name] = not str(getattr(module, "__file__", "")).endswith(".py")
    return status
