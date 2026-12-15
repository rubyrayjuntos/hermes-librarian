"""First-run failure paths found by the install lifecycle run (docs/ops/install-lifecycle.md).

Each test states the behaviour a user needs. The ones v1.7.0 gets wrong are
``xfail(strict=True)``: they start failing when the bug is fixed, so the fix
must remove the marker.
"""
from __future__ import annotations

import importlib
import json

import pytest


@pytest.mark.xfail(strict=True, reason="v1.7.0: tiktoken downloads cl100k_base on first use; "
                   "offline or firewalled, the import raises and the provider cannot load (F3)")
def test_tokens_import_survives_an_offline_tiktoken(monkeypatch):
    tiktoken = pytest.importorskip("tiktoken")

    def offline(name):
        raise ConnectionError("openaipublic.blob.core.windows.net unreachable")

    monkeypatch.setattr(tiktoken, "get_encoding", offline)
    import hermes_memory.tokens as tokens
    try:
        reloaded = importlib.reload(tokens)
        assert reloaded.count_tokens("four words of text") >= 1
        assert reloaded.truncate_tokens("x" * 100, 5)
    finally:
        monkeypatch.undo()
        importlib.reload(tokens)


@pytest.mark.xfail(strict=True, reason="v1.7.0: installing from the wheel attached to the GitHub "
                   "Release (a file: URL) cannot seed ~/.hermes/hermes-memory/venv (F2)")
def test_front_door_accepts_a_local_wheel(tmp_path):
    from hermes_memory.librarian_install import _spec_from_direct_url

    wheel = tmp_path / "hermes_memory-1.7.0-py3-none-any.whl"
    wheel.write_bytes(b"PK")
    direct_url = json.dumps({"url": wheel.as_uri(), "archive_info": {}})
    assert _spec_from_direct_url(direct_url) == str(wheel)


def test_front_door_accepts_the_documented_git_pin():
    from hermes_memory.librarian_install import _spec_from_direct_url

    direct_url = json.dumps({
        "url": "https://github.com/rubyrayjuntos/hermes-memory",
        "vcs_info": {"vcs": "git", "commit_id": "8" * 40, "requested_revision": "v1.7.0"},
    })
    assert _spec_from_direct_url(direct_url) == (
        "git+https://github.com/rubyrayjuntos/hermes-memory@" + "8" * 40)
