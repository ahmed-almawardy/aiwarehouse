"""Compile the hot-path kernels in app/speedups with Cython.

    pip install "Cython>=3.0,<4" setuptools
    python setup_speedups.py build_ext --inplace

The extensions are written next to their .py sources and are picked up automatically.
Without them the same code runs as plain Python. Remove them with:
    python setup_speedups.py clean_speedups
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

from setuptools import Command, setup

ROOT = Path(__file__).resolve().parent
KERNELS = ["app/speedups/stock_aggregation.py", "app/speedups/text.py", "app/speedups/accounting.py", "app/speedups/store_pages.py"]


class CleanSpeedups(Command):
    description = "remove compiled kernels and generated C files"
    user_options: list = []

    def initialize_options(self) -> None: ...
    def finalize_options(self) -> None: ...

    def run(self) -> None:
        for pattern in ("*.so", "*.pyd", "*.c", "*.html"):
            for path in (ROOT / "app" / "speedups").glob(pattern):
                path.unlink()
                print(f"removed {path.relative_to(ROOT)}")
        shutil.rmtree(ROOT / "build", ignore_errors=True)


def extensions():
    from Cython.Build import cythonize

    return cythonize(
        KERNELS,
        language_level=3,
        annotate="--annotate" in sys.argv,
        compiler_directives={
            "boundscheck": False,
            "wraparound": False,
            "initializedcheck": False,
            "cdivision": True,
            "binding": True,  # keep signatures/docstrings visible to Python tooling
            "embedsignature": True,
        },
    )


if "--annotate" in sys.argv:
    sys.argv.remove("--annotate")

setup(
    name="aiwarehouse-speedups",
    packages=[],
    ext_modules=[] if "clean_speedups" in sys.argv else extensions(),
    cmdclass={"clean_speedups": CleanSpeedups},
)
