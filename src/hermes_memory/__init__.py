"""Deprecated import name. The package is ``hermes_librarian`` since v1.8.0.

``import hermes_memory`` and ``import hermes_memory.<module>`` keep working and
return the ``hermes_librarian`` modules themselves (one module object, so module
state is shared). A DeprecationWarning is emitted once per process.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import sys
import warnings

_OLD = "hermes_memory"
_NEW = "hermes_librarian"

warnings.warn(
    "The 'hermes_memory' package was renamed to 'hermes_librarian'; "
    "'import hermes_memory' still works but is deprecated.",
    DeprecationWarning,
    stacklevel=2,
)


class _AliasLoader(importlib.abc.Loader):
    def __init__(self, real: str) -> None:
        self.real = real

    def create_module(self, spec):
        return importlib.import_module(self.real)

    def exec_module(self, module) -> None:
        return None

    def get_code(self, fullname):
        # Lets ``python -m hermes_memory.<module>`` run the real module.
        real_spec = importlib.util.find_spec(self.real)
        get_code = getattr(real_spec.loader, "get_code", None) if real_spec else None
        return get_code(self.real) if get_code else None

    def is_package(self, fullname) -> bool:
        real_spec = importlib.util.find_spec(self.real)
        return bool(real_spec and real_spec.submodule_search_locations is not None)


class _AliasFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if not fullname.startswith(_OLD + "."):
            return None
        real = _NEW + fullname[len(_OLD):]
        try:
            real_spec = importlib.util.find_spec(real)
        except (ImportError, AttributeError, ValueError):
            return None
        if real_spec is None:
            return None
        is_pkg = real_spec.submodule_search_locations is not None
        spec = importlib.machinery.ModuleSpec(fullname, _AliasLoader(real), is_package=is_pkg)
        if is_pkg:
            spec.submodule_search_locations = list(real_spec.submodule_search_locations or [])
        return spec


if not any(type(finder).__name__ == "_AliasFinder" and getattr(finder, "__module__", "").startswith(_OLD)
           for finder in sys.meta_path):
    sys.meta_path.insert(0, _AliasFinder())

# The old package name resolves to the real package object.
sys.modules[_OLD] = importlib.import_module(_NEW)
