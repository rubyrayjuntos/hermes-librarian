"""Tests for scripts/docs_map.py: documentation map generation and checks."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "docs_map.py"
spec = importlib.util.spec_from_file_location("docs_map", SCRIPT)
docs_map = importlib.util.module_from_spec(spec)
sys.modules["docs_map"] = docs_map
spec.loader.exec_module(docs_map)

MAP_HEAD = """pieces:
  - "retrieve"
  - "whole-project"
types:
  - "user guide"
  - "archive"
  - "standard repo file"
states:
  - "current"
  - "archived"
docs:
"""


def entry(path, title="A document", piece="whole-project", typ="user guide", state="current"):
    return (f'  - path: "{path}"\n    title: "{title}"\n    piece: "{piece}"\n'
            f'    type: "{typ}"\n    state: "{state}"\n')


def make_repo(tmp_path: Path, files: dict[str, str], entries: list[str]) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "map.yml").write_text(MAP_HEAD + "".join(entries), encoding="utf-8")
    regenerate(root)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


def regenerate(root: Path) -> None:
    data = docs_map.parse_map((root / "docs" / "map.yml").read_text(encoding="utf-8"))
    index = root / "docs" / "README.md"
    actual = index.read_text(encoding="utf-8") if index.exists() else ""
    index.write_text(docs_map.render_index(data, docs_map.kept_text(actual)), encoding="utf-8")


def kinds(problems):
    return sorted(p.split(":", 1)[0] for p in problems)


BASE_FILES = {"README.md": "# Top\n\nSee [docs](docs/README.md).\n", "docs/guide.md": "# Guide\n"}
BASE_ENTRIES = [
    entry("README.md", "Project README", typ="standard repo file"),
    entry("docs/guide.md", "Guide"),
    entry("docs/README.md", "Documentation map", typ="standard repo file"),
]


def test_clean_repository_reports_nothing(tmp_path):
    root = make_repo(tmp_path, BASE_FILES, BASE_ENTRIES)
    assert docs_map.check(root) == []


def test_document_missing_from_map(tmp_path):
    root = make_repo(tmp_path, {**BASE_FILES, "docs/new.md": "# New\n"}, BASE_ENTRIES)
    assert kinds(docs_map.check(root)) == ["doc-missing-from-map"]


def test_map_entry_without_file(tmp_path):
    root = make_repo(tmp_path, BASE_FILES, BASE_ENTRIES + [entry("docs/gone.md")])
    assert "map-entry-without-file" in kinds(docs_map.check(root))  # the generated index also links the missing file


@pytest.mark.parametrize("field,value,kind", [
    ("piece", "storage", "unknown-piece"),
    ("typ", "memo", "unknown-type"),
    ("state", "draft", "unknown-state"),
])
def test_unknown_piece_type_or_state(tmp_path, field, value, kind):
    bad = entry("docs/guide.md", **{field: value})
    root = make_repo(tmp_path, BASE_FILES, [BASE_ENTRIES[0], bad, BASE_ENTRIES[2]])
    assert kind in kinds(docs_map.check(root))


def test_archived_document_outside_archive(tmp_path):
    files = {**BASE_FILES, "docs/old.md": "# Old\n"}
    entries = BASE_ENTRIES + [entry("docs/old.md", typ="archive", state="archived")]
    root = make_repo(tmp_path, files, entries)
    assert kinds(docs_map.check(root)) == ["archived-outside-archive"]


def test_archived_document_inside_archive_is_fine(tmp_path):
    files = {**BASE_FILES, "docs/archive/old.md": "# Old\n"}
    entries = BASE_ENTRIES + [entry("docs/archive/old.md", typ="archive", state="archived")]
    root = make_repo(tmp_path, files, entries)
    assert docs_map.check(root) == []


def test_stale_generated_index(tmp_path):
    root = make_repo(tmp_path, BASE_FILES, BASE_ENTRIES)
    index = root / "docs" / "README.md"
    index.write_text(index.read_text(encoding="utf-8") + "\nhand edit\n", encoding="utf-8")
    assert kinds(docs_map.check(root)) == ["stale-index"]


def test_generated_index_keeps_kept_text_and_lists_every_document(tmp_path):
    root = make_repo(tmp_path, BASE_FILES, BASE_ENTRIES)
    index = root / "docs" / "README.md"
    text = index.read_text(encoding="utf-8")
    text = text.replace(docs_map.INTRO_END, "Kept note.\n\n" + docs_map.INTRO_END) if docs_map.INTRO_END in text else (
        text + f"\n{docs_map.INTRO_START}\n\nKept note.\n\n{docs_map.INTRO_END}\n")
    index.write_text(text, encoding="utf-8")
    regenerate(root)
    out = index.read_text(encoding="utf-8")
    assert "Kept note." in out
    for path in ("../README.md", "guide.md", "README.md"):
        assert f"]({path})" in out
    assert docs_map.check(root) == []


def test_broken_relative_link(tmp_path):
    files = {**BASE_FILES, "docs/guide.md": "# Guide\n\n[missing](missing.md) and [ok](README.md)\n"}
    root = make_repo(tmp_path, files, BASE_ENTRIES)
    problems = docs_map.check(root)
    assert kinds(problems) == ["broken-link"]
    assert "docs/guide.md: missing.md" in problems[0]


def test_links_in_code_urls_and_anchors_are_not_checked(tmp_path):
    text = ("# Guide\n\n`[x](nope.md)`\n\n```\n[y](also-nope.md)\n```\n\n"
            "[web](https://example.com/a.md) [anchor](#guide) [enc](a%20b.md)\n")
    files = {**BASE_FILES, "docs/guide.md": text, "docs/a b.md": "# AB\n"}
    entries = BASE_ENTRIES + [entry("docs/a b.md")]
    root = make_repo(tmp_path, files, entries)
    assert docs_map.check(root) == []


def test_reference_to_path_moved_into_archive(tmp_path):
    files = {**BASE_FILES, "docs/old.md": "# Old\n", "docs/guide.md": "# Guide\n\nSee docs/old.md.\n"}
    entries = BASE_ENTRIES + [entry("docs/old.md", typ="archive", state="archived")]
    root = make_repo(tmp_path, files, entries)
    subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "base"],
                   cwd=root, check=True)
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD"], cwd=root, check=True)
    (root / "docs" / "archive").mkdir()
    subprocess.run(["git", "mv", "docs/old.md", "docs/archive/old.md"], cwd=root, check=True)
    m = root / "docs" / "map.yml"
    m.write_text(m.read_text(encoding="utf-8").replace('"docs/old.md"', '"docs/archive/old.md"'), encoding="utf-8")
    regenerate(root)
    problems = docs_map.check(root)
    assert kinds(problems) == ["moved-path-reference"]
    assert "docs/guide.md" in problems[0]


def run_cli(root, *args):
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *args],
                          capture_output=True, text=True)


def test_cli_exit_codes(tmp_path):
    root = make_repo(tmp_path, {**BASE_FILES, "docs/new.md": "# New\n"}, BASE_ENTRIES)
    strict = run_cli(root, "--check")
    assert strict.returncode == 1
    assert "doc-missing-from-map: docs/new.md" in strict.stdout
    report = run_cli(root, "--check", "--report-only")
    assert report.returncode == 0
    assert "1 problem(s)" in report.stdout


def test_repository_map_parses_and_index_is_current():
    root = SCRIPT.parents[1]
    if not (root / "docs" / "map.yml").exists():
        pytest.skip("repository has no docs/map.yml")
    data = docs_map.parse_map((root / "docs" / "map.yml").read_text(encoding="utf-8"))
    index = (root / "docs" / "README.md").read_text(encoding="utf-8")
    assert index == docs_map.render_index(data, docs_map.kept_text(index))
