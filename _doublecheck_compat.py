"""Resolve legacy top-level entry points to the DoubleCheck package."""

import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType


def legacy_module(name: str) -> ModuleType:
    source = Path(__file__).with_name("src")
    if not (source / "doublecheck" / "__init__.py").is_file():
        return import_module(f"doublecheck.{name}")
    sys.path.insert(0, str(source))
    try:
        return import_module(f"doublecheck.{name}")
    finally:
        sys.path.remove(str(source))
