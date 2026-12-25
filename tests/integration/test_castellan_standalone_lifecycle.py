"""PR 7 standalone lifecycle (#334, D3/D4 #335/#338, AC-03).

The complete core lifecycle through the public API only, on a
disposable migrated database, with no Hermes process, home, or config:
open -> record_turn (ingest) -> close (drain deadline) -> reopen ->
prefetch + search_memory find the ingested turn -> close. HOME is
redirected to a tmp directory for the whole test and the test asserts
no ``.hermes`` tree is created or consulted. Real local ONNX
embeddings; no legacy provider, no direct store calls.
"""
from __future__ import annotations

import os
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan import (
    AuthorityPolicy,
    CastellanConfig,
    open_castellan,
    prefetch,
    record_turn,
    search_memory,
)
from castellan.embedding import warm_local_embedder

pytestmark = pytest.mark.integration

ACTIONS = ("open", "prefetch", "record_turn", "search_memory")

MARKER = "Zyzzogeton"
USER_TURN = (
    "Standalone lifecycle probe: the Zyzzogeton key is stored under "
    "the blue pot by the garden gate, and the vault code rotates "
    "every spring equinox without exception."
)
ASSISTANT_TURN = "Noted: Zyzzogeton key location and vault rotation recorded."


@pytest.fixture
def guarded_config(request, hermes_test_dsn, tmp_path, monkeypatch):
    """Disposable target only; HOME points at tmp so any Hermes-home
    access would be visible as a created tree (none may appear)."""
    import psycopg

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("HERMES_HOME", raising=False)
    try:
        parts = urlsplit(hermes_test_dsn)
        port = parts.port or 5432
        assert parts.scheme in ("postgres", "postgresql")
        assert parts.hostname in ("127.0.0.1", "localhost", "::1")
        assert port not in (5450, 5452)
        assert parts.path == "/hermes_test"
        assert parts.username and parts.password
        assert not parts.query and not parts.fragment
    except (ValueError, AssertionError):
        pytest.fail("refusing non-disposable database target", pytrace=False)
    pw = unquote(parts.password)
    with psycopg.connect(
        host=parts.hostname, port=port, dbname="postgres",
        user=unquote(parts.username), password=pw,
        connect_timeout=5,
    ) as conn:
        names = conn.execute("SELECT datname FROM pg_database").fetchall()
    assert not any(name.startswith("hermes_memory") for (name,) in names)
    request.getfixturevalue("migrated_db")
    config = CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": unquote(parts.password)},
        host=parts.hostname, port=port, user=unquote(parts.username),
        database="hermes_test",
        application_name=f"castellan-standalone-{uuid4().hex[:8]}",
        embed_cache_dir=str(tmp_path / "models"),
        open_timeout_s=15, close_timeout_s=10)
    # Download the model into the disposable cache now, during setup.
    # Otherwise the first embed pays the download inside the reopened
    # prefetch, whose budget is the 2-second default, and a slow download
    # fails the search instead of the network. Same pattern as the
    # warm-up suite's settings fixture.
    warm_local_embedder(cache_dir=str(tmp_path / "models"))
    return config


def _policy(owner: str):
    policy = AuthorityPolicy()
    caller = policy.issue_subject("standalone-client")
    policy.grant(caller, owner=owner, scope="notes", actions=ACTIONS)
    return policy, caller


async def test_open_ingest_restart_search_close_core_only(
        guarded_config, tmp_path):
    owner = f"pr7-standalone-{uuid4().hex[:12]}"
    policy, caller = _policy(owner)
    session = f"standalone-{uuid4().hex[:8]}"

    # --- first open: ingest one turn, then close (drain on close) ---
    async with open_castellan(
            config=guarded_config, policy=policy, caller=caller,
            version="0.1", principal="python", owner=owner,
            scope="notes") as handle:
        result = await record_turn(
            handle, caller, session_id=session,
            user_content=USER_TURN, assistant_content=ASSISTANT_TURN)
        assert result.status == "admitted", result

    # --- reopen: the turn must be searchable through the API ---
    policy2, caller2 = _policy(owner)
    async with open_castellan(
            config=guarded_config, policy=policy2, caller=caller2,
            version="0.1", principal="python", owner=owner,
            scope="notes") as handle:
        evidence = await prefetch(
            handle, caller2, query="Where is the Zyzzogeton key stored?")
        assert evidence.status == "ok", evidence
        assert MARKER in evidence.rendered_evidence
        assert "blue pot" in evidence.rendered_evidence

        found = await search_memory(
            handle, caller2, query="Zyzzogeton key under the blue pot")
        # SearchMemoryResult shape: payload + rendered + recall_src.
        assert found.rendered and found.rendered != "no matches", found
        assert MARKER in found.rendered

    # No Hermes home/config was created or consulted anywhere.
    assert not (tmp_path / ".hermes").exists()
    assert os.environ.get("HERMES_HOME") is None
