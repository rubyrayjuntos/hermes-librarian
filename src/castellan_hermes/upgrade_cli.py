#!/usr/bin/env python3
"""hermes-librarian-upgrade: upgrade an install to this build and move a
pre-1.8.0 (``hybrid-age``) install to The Hermes Librarian names.

One command. It runs the installer, which first migrates an older install
(config backup, ``memory.provider``, config block, env names, skills, state
files) and keeps the old ``plugins/hybrid-age`` directory as a real-copy shim.
Running it again changes nothing more.

``hermes-memory-upgrade`` runs the same code, with a deprecation warning.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hermes_librarian import __version__


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog="hermes-librarian-upgrade",
        description=(
            f"Upgrade The Hermes Librarian to {__version__}. Migrates a pre-1.8.0 "
            "(hybrid-age) install to the Hermes Librarian names. Safe to run again."
        ),
        add_help=True,
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="Show what the name migration would change, and change nothing")
    parser.add_argument("--yes", action="store_true", default=True,
                        help="Assume yes to all prompts (default)")
    args, rest = parser.parse_known_args(argv)
    if any(flag in rest for flag in ("--from-dsn", "--to-dsn")):
        print(
            "hermes-librarian-upgrade no longer moves data between databases. "
            "Use hermes-librarian-migrate for that.",
            file=sys.stderr,
        )
        return 2

    home = Path.home() / ".hermes"
    from castellan_hermes.rename_migration import (
        format_report,
        legacy_install_present,
        run_migration,
    )

    if args.dry_run:
        if legacy_install_present(home):
            print("Dry run: the name migration would do this:")
            print(format_report(run_migration(home, dry_run=True)))
        else:
            print("Dry run: no pre-1.8.0 names found.")
        return 0

    from castellan_hermes.install_cli import main as install_main
    forwarded = [arg for arg in rest if arg != "--yes"] + ["--yes"]
    return install_main(forwarded)


if __name__ == "__main__":
    raise SystemExit(main())
