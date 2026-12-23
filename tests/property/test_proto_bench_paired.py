import os
import subprocess

import pytest
from hypothesis import given
from hypothesis import strategies as st
from scripts import proto_bench_paired as pbp
from scripts.proto_bench_paired import compare, evidence_signature


@given(st.lists(st.integers(min_value=1,max_value=100000),max_size=30),st.text())
def test_signatures_preserve_order_and_bytes(ids,text):
    rendered=''.join(f'<span id="{i}">x</span>' for i in ids)
    sig=evidence_signature(rendered,'ok',None,len(ids),[])
    assert sig['ordered_ids']==ids
    assert all(compare(sig,sig).values())
    changed=evidence_signature(rendered+text+'!', 'ok',None,len(ids),[])
    assert not compare(sig,changed)['sha256']
    if ids != ids[::-1]:
        rev=evidence_signature(''.join(f'<span id="{i}">x</span>' for i in ids[::-1]),'ok',None,len(ids),[])
        assert not compare(sig,rev)['ordered_ids']

@given(st.sampled_from(['ok','empty','timeout','error']), st.sampled_from(['ok','empty','timeout','error']))
def test_status_difference_even_for_identical_empty_bytes(left,right):
    a=evidence_signature('',left,None,0,[])
    b=evidence_signature('',right,None,0,[])
    assert compare(a,b)['status']==(left==right)

# --- Candidate check and embedding cache (live-run preflight fixes) -------------


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    (r / "a.txt").write_text("one\n")
    _git(r, "add", "a.txt")
    _git(r, "commit", "-q", "-m", "init")
    return r


def test_candidate_default_is_accepted_mvp():
    assert pbp.SHA == "9a29df580f0629de7e47cb2d8ddb59a9c2783fc6"


def test_candidate_check_returns_real_head(repo):
    head = _git(repo, "rev-parse", "HEAD")
    assert pbp.verify_candidate(head, repo=repo) == head


def test_candidate_check_rejects_other_commit(repo):
    with pytest.raises(pbp.CandidateCheckError, match="does not match"):
        pbp.verify_candidate(pbp.SHA, repo=repo)


def test_candidate_check_rejects_modified_tracked_file(repo):
    head = _git(repo, "rev-parse", "HEAD")
    (repo / "a.txt").write_text("changed\n")
    with pytest.raises(pbp.CandidateCheckError, match="modified tracked"):
        pbp.verify_candidate(head, repo=repo)


def test_candidate_check_rejects_short_or_bad_sha(repo):
    head = _git(repo, "rev-parse", "HEAD")
    for bad in (head[:8], "HEAD", ""):
        with pytest.raises(pbp.CandidateCheckError):
            pbp.verify_candidate(bad, repo=repo)


def test_candidate_check_ignores_untracked_files(repo):
    head = _git(repo, "rev-parse", "HEAD")
    (repo / "untracked.txt").write_text("x\n")
    assert pbp.verify_candidate(head, repo=repo) == head


def test_default_embed_cache_is_outside_hermes(tmp_path, monkeypatch):
    monkeypatch.setattr(pbp.Path, "home", classmethod(lambda cls: tmp_path))
    cache = pbp.resolve_embed_cache(None)
    assert cache == (tmp_path / "castellan-mlflow" / "models").resolve()
    assert ".hermes" not in cache.parts


def test_embed_cache_refuses_paths_inside_hermes(tmp_path, monkeypatch):
    monkeypatch.setattr(pbp.Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / ".hermes").mkdir()
    for bad in (tmp_path / ".hermes", tmp_path / ".hermes" / "hermes-librarian" / "models",
                tmp_path / "elsewhere" / ".." / ".hermes" / "models"):
        with pytest.raises(pbp.EmbedCacheError):
            pbp.resolve_embed_cache(str(bad))


def test_embed_cache_refuses_symlink_into_hermes(tmp_path, monkeypatch):
    monkeypatch.setattr(pbp.Path, "home", classmethod(lambda cls: tmp_path))
    target = tmp_path / ".hermes" / "models"
    target.mkdir(parents=True)
    link = tmp_path / "models-link"
    link.symlink_to(target)
    with pytest.raises(pbp.EmbedCacheError):
        pbp.resolve_embed_cache(str(link))
    nested = tmp_path / "outer"
    nested.mkdir()
    (nested / "inner").symlink_to(tmp_path / ".hermes")
    with pytest.raises(pbp.EmbedCacheError):
        pbp.resolve_embed_cache(str(nested / "inner" / "models"))


def test_embed_cache_refuses_hermes_home_env(tmp_path, monkeypatch):
    monkeypatch.setattr(pbp.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    custom = tmp_path / "custom-hermes-home"
    custom.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(custom))
    with pytest.raises(pbp.EmbedCacheError):
        pbp.resolve_embed_cache(str(custom / "models"))


def test_embed_cache_accepts_other_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(pbp.Path, "home", classmethod(lambda cls: tmp_path))
    ok = tmp_path / "castellan-mlflow" / "models"
    assert pbp.resolve_embed_cache(str(ok)) == ok.resolve()


def test_script_source_has_no_hardcoded_hermes_cache():
    src = (pbp.Path(pbp.__file__)).read_text()
    assert ".hermes/hermes-librarian/models" not in src
    assert "rev-parse','HEAD'], text=True).strip() == SHA" not in src


def test_model_revision_from_snapshot_dir(tmp_path):
    snap = tmp_path / "models--nomic-ai--nomic-embed-text-v1.5" / "snapshots" / ("e" * 40)
    snap.mkdir(parents=True)
    (snap / "model.onnx").write_bytes(b"x")
    assert pbp.model_revision(tmp_path) == {"model_id": "nomic-ai/nomic-embed-text-v1.5",
                                            "revisions": ["e" * 40]}
    assert pbp.model_revision(tmp_path / "missing")["revisions"] == []


def test_cli_exposes_candidate_and_cache_flags():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(pbp.Path(pbp.__file__).resolve().parents[1])
    out = subprocess.run([os.sys.executable, "-m", "scripts.proto_bench_paired", "--help"],
                         capture_output=True, text=True, env=env,
                         cwd=str(pbp.Path(pbp.__file__).resolve().parents[1]))
    assert out.returncode == 0, out.stderr
    assert "--candidate-sha" in out.stdout and "--embed-cache" in out.stdout
