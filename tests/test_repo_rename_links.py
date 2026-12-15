"""Repo links point at the renamed GitHub repository (rubyrayjuntos/hermes-librarian).

The repository was renamed from rubyrayjuntos/hermes-memory on 2026-12-15. GitHub
redirects the old URL, but every install link, clone URL and issue/PR link in the
tree should name the new repository.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OLD_SLUG = "rubyrayjuntos/" + "hermes-memory"
NEW_SLUG = "rubyrayjuntos/hermes-librarian"

# Frozen evaluation/report artifacts and recorded fixtures keep the URL that was
# current when they were produced; they are evidence, not install instructions.
ALLOWED_PREFIXES = ("docs/evals/", "docs/reports/", "docs/archive/")


def _tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def test_no_tracked_file_links_to_the_old_repository_slug():
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    offenders = []
    for rel in _tracked_files():
        if rel.startswith(ALLOWED_PREFIXES) or rel == "tests/test_repo_rename_links.py":
            continue
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if OLD_SLUG in line:
                offenders.append(f"{rel}:{n}")
    assert offenders == [], "old repository slug still referenced: " + ", ".join(offenders)


def test_missing_build_info_message_names_the_new_repository(tmp_path):
    from hermes_librarian import bundled

    with pytest.raises(SystemExit) as exc:
        bundled.read_build_info(tmp_path)
    msg = str(exc.value).replace("\n", "")
    assert f"git+https://github.com/{NEW_SLUG}@<tag>" in msg
    assert OLD_SLUG not in msg


def test_release_check_accepts_the_new_repository_pin():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "release_check", ROOT / "scripts" / "release_check.py"
    )
    rc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rc)
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"git+https://github.com/{NEW_SLUG}@" in text


def test_launch_post_default_repository_is_the_new_slug():
    src = (ROOT / "scripts" / "launch" / "launch_post.py").read_text(encoding="utf-8")
    assert f'"GITHUB_REPOSITORY", "{OLD_SLUG}"' not in src
    assert f'"GITHUB_REPOSITORY", "{NEW_SLUG}"' in src
