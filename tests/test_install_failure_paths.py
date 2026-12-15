"""First-run failure paths found by the install lifecycle run (docs/ops/install-lifecycle.md).

Each test states the behaviour a user needs. The ones v1.7.0 gets wrong are
``xfail(strict=True)``: they start failing when the bug is fixed, so the fix
must remove the marker.
"""
from __future__ import annotations

import importlib
import json
import logging

import pytest


def test_tokens_import_survives_an_offline_tiktoken(monkeypatch, caplog):
    tiktoken = pytest.importorskip("tiktoken")

    def offline(name):
        raise ConnectionError("openaipublic.blob.core.windows.net unreachable")

    import hermes_librarian.tokens as tokens  # first import happens online

    monkeypatch.setattr(tiktoken, "get_encoding", offline)
    try:
        with caplog.at_level(logging.WARNING, logger="hermes_librarian.tokens"):
            reloaded = importlib.reload(tokens)
        assert reloaded.count_tokens("four words of text") >= 1
        assert reloaded.truncate_tokens("x" * 100, 5)
        # The character estimate: len // 4 tokens, max_tokens * 4 characters kept.
        assert reloaded.count_tokens("x" * 100) == 25
        assert reloaded.truncate_tokens("x" * 100, 5) == "x" * 20
        warnings = [r for r in caplog.records if r.name == "hermes_librarian.tokens"]
        assert len(warnings) == 1
        assert "character estimate" in warnings[0].getMessage()
    finally:
        monkeypatch.undo()
        importlib.reload(tokens)


def test_front_door_accepts_a_local_wheel(tmp_path):
    from hermes_librarian.librarian_install import _spec_from_direct_url

    wheel = tmp_path / "hermes_librarian-1.7.0-py3-none-any.whl"
    wheel.write_bytes(b"PK")
    direct_url = json.dumps({"url": wheel.as_uri(), "archive_info": {}})
    assert _spec_from_direct_url(direct_url) == str(wheel)


def test_front_door_refuses_a_wheel_that_is_gone(tmp_path):
    from hermes_librarian.librarian_install import _spec_from_direct_url

    gone = tmp_path / "hermes_librarian-1.8.0-py3-none-any.whl"
    assert _spec_from_direct_url(json.dumps({"url": gone.as_uri(), "archive_info": {}})) is None


def test_front_door_accepts_the_documented_git_pin():
    from hermes_librarian.librarian_install import _spec_from_direct_url

    direct_url = json.dumps({
        "url": "https://github.com/rubyrayjuntos/hermes-librarian",
        "vcs_info": {"vcs": "git", "commit_id": "8" * 40, "requested_revision": "v1.7.0"},
    })
    assert _spec_from_direct_url(direct_url) == (
        "git+https://github.com/rubyrayjuntos/hermes-librarian@" + "8" * 40)
