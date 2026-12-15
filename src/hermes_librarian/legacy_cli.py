"""Deprecated ``hermes-memory-*`` console scripts (pre-v1.8.0 names).

Each one prints a one-line warning to stderr and runs the matching
``hermes-librarian-*`` command with the same arguments.
"""

from __future__ import annotations

import sys
from typing import Callable, Optional


def _warn(old: str) -> None:
    new = "hermes-librarian-" + old.removeprefix("hermes-memory-")
    print(f"warning: {old} was renamed to {new}; the old command still works but is deprecated.",
          file=sys.stderr)


def _run(old: str, target: Callable[..., object], argv: Optional[list[str]] = None):
    _warn(old)
    return target(argv)


def install(argv=None):
    from .install_cli import main
    return _run("hermes-memory-install", main, argv)


def uninstall(argv=None):
    from .uninstall_cli import main
    return _run("hermes-memory-uninstall", main, argv)


def upgrade(argv=None):
    from .upgrade_cli import main
    return _run("hermes-memory-upgrade", main, argv)


def verify(argv=None):
    from .verify import main
    return _run("hermes-memory-verify", main, argv)


def migrate(argv=None):
    import sys as _sys

    from .migrate_cli import main
    _warn("hermes-memory-migrate")
    if argv is not None:
        saved = _sys.argv
        _sys.argv = [saved[0], *argv]
        try:
            return main()
        finally:
            _sys.argv = saved
    return main()


def ingest(argv=None):
    from .ingest import main
    return _run("hermes-memory-ingest", main, argv)


def bench(argv=None):
    from .bench.cli import main
    return _run("hermes-memory-bench", main, argv)


def api(argv=None):
    from .graph_api import main
    return _run("hermes-memory-api", main, argv)


def backfill_about(argv=None):
    from .backfill import main
    return _run("hermes-memory-backfill-about", main, argv)


def backfill(argv=None):
    from .backfill import deprecated_main
    return _run("hermes-memory-backfill", deprecated_main, argv)


def doctor(argv=None):
    from .module_doctor import main
    return _run("hermes-memory-doctor", main, argv)
