"""Tests for scripts/spec_index.py — spec fragment ecosystem checks."""

import importlib.util
import json
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "spec_index.py"
spec = importlib.util.spec_from_file_location("spec_index", SCRIPT)
spec_index = importlib.util.module_from_spec(spec)
sys.modules["spec_index"] = spec_index
spec.loader.exec_module(spec_index)


def write_fragment(directory: Path, spec_id: str, **overrides) -> Path:
    meta = {
        "spec_id": spec_id,
        "title": f"Contract {spec_id}",
        "status": "accepted",
        "vision_outcome": "V2",
        "primary_kpi": "K6 · Provenance",
        "issues": "[289]",
        "release_rows": "[OC-MVP-3]",
    }
    meta.update(overrides)
    lines = ["---"] + [f"{k}: {v}" for k, v in meta.items() if v is not None] + ["---", "", "Body."]
    path = directory / f"{spec_id}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def codes(anomalies):
    return sorted(a.code for a in anomalies)


def test_valid_fragment_is_clean(tmp_path):
    write_fragment(tmp_path, "D-MVP-8")
    fragments = spec_index.load_fragments(tmp_path)
    assert len(fragments) == 1
    assert spec_index.validate(fragments) == []


def test_missing_and_malformed_fields(tmp_path):
    write_fragment(
        tmp_path,
        "X-1",
        title=None,
        status="banana",
        vision_outcome="V9",
        primary_kpi="provenance",
        issues="[]",
    )
    anomalies = spec_index.validate(spec_index.load_fragments(tmp_path))
    assert codes(anomalies) == [
        "bad-kpi",
        "bad-status",
        "bad-vision-outcome",
        "missing-field",
        "orphan-fragment",
    ]


def test_duplicate_and_filename_mismatch(tmp_path):
    write_fragment(tmp_path, "A-1")
    path = write_fragment(tmp_path, "B-2")
    path.rename(tmp_path / "C-3.md")
    anomalies = spec_index.validate(spec_index.load_fragments(tmp_path))
    assert codes(anomalies) == ["filename-mismatch"]
    write_fragment(tmp_path, "A-1", title="Copy")
    # second write overwrites; simulate duplicate via another file
    dup = tmp_path / "A-1-copy.md"
    dup.write_text((tmp_path / "A-1.md").read_text(encoding="utf-8"), encoding="utf-8")
    anomalies = spec_index.validate(spec_index.load_fragments(tmp_path))
    assert "duplicate-spec-id" in codes(anomalies)


def test_supersession_rules(tmp_path):
    write_fragment(tmp_path, "OLD-1", status="superseded", superseded_by="NEW-1")
    write_fragment(tmp_path, "NEW-1", supersedes="[OLD-1, GONE-1]")
    anomalies = spec_index.validate(spec_index.load_fragments(tmp_path))
    assert codes(anomalies) == ["dangling-supersedes"]


def test_superseded_not_marked(tmp_path):
    write_fragment(tmp_path, "OLD-1")
    write_fragment(tmp_path, "NEW-1", supersedes="[OLD-1]")
    anomalies = spec_index.validate(spec_index.load_fragments(tmp_path))
    assert codes(anomalies) == ["superseded-not-marked"]


def test_index_and_matrix_render(tmp_path):
    write_fragment(tmp_path, "D-MVP-8")
    write_fragment(tmp_path, "OC-MVP-3", primary_kpi="K7 · Explainable recall", vision_outcome="V3")
    rendered = spec_index.render_index(spec_index.load_fragments(tmp_path))
    assert "Do not edit by hand" in rendered
    assert "[D-MVP-8](fragments/D-MVP-8.md)" in rendered
    assert "| V3 | K7 · Explainable recall | [OC-MVP-3](fragments/OC-MVP-3.md) |" in rendered


def test_check_json_report(tmp_path, capsys):
    write_fragment(tmp_path, "X-1", issues="[]")
    rc = spec_index.main(["--check", "--json", "--fragments", str(tmp_path)])
    assert rc == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert report["fragments"] == 1
    assert report["anomalies"][0]["code"] == "orphan-fragment"


def test_generate_writes_index(tmp_path):
    write_fragment(tmp_path, "D-MVP-8")
    out = tmp_path / "INDEX.md"
    rc = spec_index.main(["--fragments", str(tmp_path), "--out", str(out)])
    assert rc == 0
    assert "Specification index" in out.read_text(encoding="utf-8")
