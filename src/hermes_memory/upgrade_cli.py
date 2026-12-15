#!/usr/bin/env python3
"""hermes-memory-upgrade: print the upgrade steps that are tested.

Until v1.7.2 this command tried to migrate the old :5440 development database
to :5450 and looked for ``scripts/migrate.py`` beside the package, which a pip
install does not have, so it failed for every installed user (F8 in
docs/ops/install-lifecycle.md). The upgrade that works, and that the
``install lifecycle (upgrade)`` CI job runs, is: install the new release into
the same environment, then run ``hermes-memory-install --yes`` again. The
installer keeps the database, applies any new migrations, and re-copies the
plugin. This command prints those two steps; it changes nothing.
"""

from __future__ import annotations

import argparse
import sys

from hermes_memory import __version__

REPO = "https://github.com/rubyrayjuntos/hermes-memory"


def upgrade_steps(tag: str) -> str:
    return (
        f"Upgrade hermes-memory (installed: {__version__}) in two steps, in the same\n"
        "virtual environment you installed it into (README: ~/hermes-memory-cli):\n"
        "\n"
        f'  1. pip install --upgrade "git+{REPO}@{tag}"\n'
        "  2. hermes-memory-install --yes\n"
        "\n"
        "Step 2 keeps your database and memories, applies any new migrations, copies\n"
        "the new plugin, and runs hermes-memory-verify. It does not restart the Hermes\n"
        "gateway: if one is running, restart it yourself with: hermes gateway restart\n"
        "\n"
        "Yours to decide: there is no automatic backup yet. To keep a copy of your\n"
        "memories before upgrading, see the README section \"Upgrade\".\n"
        f"Releases and their notes: {REPO}/releases\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hermes-memory-upgrade",
        description=f"Print the tested steps to upgrade hermes-memory to {__version__}.",
    )
    parser.add_argument("--to", default="<new tag, for example v1.7.3>", metavar="TAG",
                        help="Release tag to show in the pip command")
    args = parser.parse_args(argv)
    sys.stdout.write(upgrade_steps(args.to))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
