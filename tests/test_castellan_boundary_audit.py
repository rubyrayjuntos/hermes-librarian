"""PR 7 boundary audit (#334, D5 #344): static + runtime enforcement.

AC-03/AC-05/AC-06 require the new core path to have zero reverse
dependencies on the Hermes application namespace and zero direct legacy
``Store`` bypass outside the core. The legacy tree is exempt: it is the
frozen comparator. This complements ``test_castellan_imports.py`` (open
path probe) with:

- an AST audit of every ``src/castellan`` module for static imports,
  dynamic-import string literals, and legacy ``Store`` construction;
- a runtime audit that imports *every* castellan submodule in a
  subprocess with a meta-path blocker on ``hermes_librarian`` and then
  asserts no legacy module leaked into ``sys.modules``.
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC_CASTELLAN = REPO / "src" / "castellan"

FORBIDDEN_ROOTS = ("hermes_librarian", "hermes_memory")


def _modules() -> list[Path]:
    return sorted(SRC_CASTELLAN.rglob("*.py"))


def test_no_static_reverse_imports() -> None:
    offenders: list[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            module: str | None = None
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module = alias.name
                    if module.split(".")[0] in FORBIDDEN_ROOTS:
                        offenders.append(
                            f"{path.relative_to(REPO)}:{node.lineno}: import {module}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module.split(".")[0] in FORBIDDEN_ROOTS:
                    offenders.append(
                        f"{path.relative_to(REPO)}:{node.lineno}: from {module}")
    assert offenders == []


def test_no_dynamic_import_of_legacy_namespace() -> None:
    """__import__/import_module called with a legacy literal is a bypass.

    Only string constants passed as arguments to a dynamic-import call
    are flagged; unrelated literals (e.g. the production database-name
    guard ``PRODUCTION_NAMES`` in ``_modules.py``) are not imports.
    """
    offenders: list[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            is_dynamic_import = (
                (isinstance(func, ast.Name) and func.id == "__import__")
                or (isinstance(func, ast.Attribute) and func.attr == "import_module")
            )
            if not is_dynamic_import:
                continue
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    for root in FORBIDDEN_ROOTS:
                        if arg.value == root or arg.value.startswith(root + "."):
                            offenders.append(
                                f"{path.relative_to(REPO)}:{node.lineno}: "
                                f"dynamic import of {arg.value!r}")
    assert offenders == []


def test_no_legacy_store_construction() -> None:
    """The core must not construct the legacy ``Store`` class (AC-06).

    A bare ``Store(...)`` call or a ``store.Store`` attribute call in
    castellan sources would be a direct-store bypass. The core's own
    types (``_StorageContext``, ``CastellanStore`` protocol,
    ``ReceptionStore``) have distinct names and are not matched.
    """
    offenders: list[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "Store":
                offenders.append(
                    f"{path.relative_to(REPO)}:{node.lineno}: Store(...) call")
            elif (
                isinstance(func, ast.Attribute)
                and func.attr == "Store"
                and isinstance(func.value, ast.Name)
                and func.value.id in ("store", "hermes_librarian")
            ):
                offenders.append(
                    f"{path.relative_to(REPO)}:{node.lineno}: store.Store(...) call")
    assert offenders == []


RUNTIME_PROBE = r"""
import importlib, json, pkgutil, sys
sys.path.insert(0, %r)
attempts = []
class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name == "hermes_librarian" or name.startswith("hermes_librarian."):
            attempts.append(name)
            raise ImportError("blocked for boundary audit: " + name)
        return None
sys.meta_path.insert(0, Blocker())
import castellan
failed = {}
for info in pkgutil.iter_modules(castellan.__path__):
    name = "castellan." + info.name
    try:
        importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001 - reported, asserted below
        failed[name] = type(exc).__name__ + ": " + str(exc)
leaked = sorted(
    m for m in sys.modules
    if m == "hermes_librarian" or m.startswith("hermes_librarian."))
print(json.dumps({"attempts": attempts, "leaked": leaked, "failed": failed}))
""" % (str(REPO / "src"),)


def test_runtime_import_of_every_core_module_touches_no_legacy(tmp_path) -> None:
    proc = subprocess.run(
        [sys.executable, "-I", "-c", RUNTIME_PROBE],
        cwd=tmp_path,  # outside the checkout
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["failed"] == {}, result["failed"]
    assert result["attempts"] == []
    assert result["leaked"] == []
