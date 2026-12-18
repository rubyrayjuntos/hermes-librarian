"""Decision-log hooks in the provider (feasibility report §14). No database.

- off by default (config, schema, env and yaml);
- recall output (prefetch, memory_get, memory_search) is identical with the log on,
  off, or broken (a sink whose emit raises);
- each hook records the right action with metadata only, never content or query text.
"""
from __future__ import annotations

import json

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from hermes_librarian.config import CONFIG_SCHEMA_FIELDS, HermesLibrarianConfig, load_config
from hermes_librarian.provider import HermesLibrarianMemoryProvider


class _Store:
    def __init__(self, rows):
        self.rows = rows

    async def vector_search(self, _literal, _k, *, agent_identity=None):
        return [dict(r) for r in self.rows]

    async def passports_for_conversations(self, _conv_ids):
        return []


class _Embedder:
    async def embed_text(self, _text, *, as_query: bool = False):
        return [1.0, 0.0]

    async def embed_texts(self, texts, *, as_query: bool = False):
        return [[1.0, 0.0] for _ in texts]


class _RecordingSink:
    def __init__(self):
        self.calls = []

    def emit(self, owner, action, target_ref=None, meta=None):
        self.calls.append((owner, action, target_ref, dict(meta or {})))


class _BrokenSink:
    def emit(self, *a, **k):
        raise RuntimeError("sink exploded")


def _row(i, body):
    return {"id": str(i), "src": "conversation", "similarity": 0.9 - i * 0.01,
            "content": body, "embedding": "[1,0]", "session_id": "s1",
            "ts": "2026-09-02T16:35:00+00:00"}


def _provider(rows, sink=None, **cfg):
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p.store = _Store(rows)
    p.pool = None
    p.embedder = _Embedder()
    cfg.setdefault("min_similarity", 0.5)
    p.config = HermesLibrarianConfig(embed_dim=2, **cfg)
    p._agent_identity = "agent-a"
    p._last_recall_count = 0
    p._recent_topics = []
    p._recent_turns = []
    p._loop = None
    p.prefetch_timeouts = 0
    p.last_prefetch_outcome = ""
    p._decisions = sink
    return p


# ---- config -------------------------------------------------------------------

def test_decision_log_is_off_by_default():
    assert HermesLibrarianConfig().decision_log is False
    field = {f["key"]: f for f in CONFIG_SCHEMA_FIELDS}["decision_log"]
    assert field["default"] is False and field["type"] == "boolean"
    assert field["env_var"] == "HERMES_LIBRARIAN_DECISION_LOG"


def _load(tmp_path, monkeypatch, body=""):
    home = tmp_path / "hermes"
    home.mkdir(exist_ok=True)
    (home / "config.yaml").write_text("hybrid_age:\n  dsn: postgres://x@h/db\n" + body)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HYBRID_AGE_DSN", "postgres://x@h/db")
    monkeypatch.chdir(tmp_path)
    return load_config()


def test_yaml_and_env_switch_it(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_LIBRARIAN_DECISION_LOG", raising=False)
    monkeypatch.delenv("HYBRID_AGE_DECISION_LOG", raising=False)
    assert _load(tmp_path, monkeypatch).decision_log is False
    assert _load(tmp_path, monkeypatch, "  decision_log: true\n").decision_log is True
    monkeypatch.setenv("HERMES_LIBRARIAN_DECISION_LOG", "off")  # kill switch wins over yaml
    assert _load(tmp_path, monkeypatch, "  decision_log: true\n").decision_log is False


def test_off_means_no_sink_is_built():
    p = _provider([])
    p._start_decision_log("postgres://unused")
    assert p._decisions is None
    assert p.decision_log_status() == {"enabled": False, "configured": False}
    p._decide("recall_expose")  # no-op, no error


# ---- recall output unchanged ------------------------------------------------------

bodies = st.lists(st.text(min_size=1, max_size=300), min_size=0, max_size=6)
queries = st.text(min_size=1, max_size=200).filter(lambda q: q.strip())


@given(bodies, queries)
@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_prefetch_output_is_identical_with_log_off_on_or_broken(texts, query):
    rows = [_row(i + 1, t) for i, t in enumerate(texts)]
    off = _provider(rows).prefetch(query)
    rec = _RecordingSink()
    on = _provider(rows, sink=rec).prefetch(query)
    broken = _provider(rows, sink=_BrokenSink()).prefetch(query)
    assert on == off
    assert broken == off
    assert len(rec.calls) == 1
    owner, action, target, meta = rec.calls[0]
    assert (owner, action, target) == ("agent-a", "recall_expose", None)
    assert meta["tool"] == "prefetch" and meta["chars"] == len(off)
    # Metadata only: nothing from the query or the recalled text.
    assert set(meta) == {"tool", "outcome", "spans", "chars", "latency_ms", "src"}
    assert isinstance(meta["latency_ms"], float) and meta["latency_ms"] >= 0.0
    assert isinstance(meta["src"], list) and all(isinstance(x, str) for x in meta["src"])
    assert all(not isinstance(v, str) or v in ("prefetch", "", "hit", "empty", "miss")
               or v.isidentifier() for v in meta.values())


def test_prefetch_error_is_logged_and_still_returns_empty():
    p = _provider([], sink=_RecordingSink())

    async def boom(_q):
        raise RuntimeError("x")

    p._aprefetch = boom
    assert p.prefetch("anything") == ""
    assert p._decisions.calls[-1][3]["outcome"] == "error"


@pytest.mark.parametrize("tool,args", [
    ("memory_get", {"ids": ["1", "2"]}),
    ("memory_search", {"query": "secret words", "k": 3}),
])
def test_memory_tools_output_identical_and_logged(tool, args):
    def make(sink):
        p = _provider([], sink=sink, tiered_injection=True)
        p._memory_tool_calls_this_turn = 0

        async def fake_get(ids, offset=0):
            return json.dumps({"result": f"got {len(ids)}"})

        async def fake_search(query, k):
            return json.dumps({"result": f"found {k}"})

        p._amemory_get = fake_get
        p._amemory_search = fake_search
        return p

    off = make(None).handle_tool_call(tool, dict(args))
    rec = _RecordingSink()
    on = make(rec).handle_tool_call(tool, dict(args))
    broken = make(_BrokenSink()).handle_tool_call(tool, dict(args))
    assert on == off == broken
    [(owner, action, _t, meta)] = rec.calls
    assert action == "recall_expose" and meta["tool"] == tool
    assert "secret" not in json.dumps(meta)


# ---- retain hooks ----------------------------------------------------------------

def test_noise_turn_logs_retain_drop_without_content(monkeypatch):
    rec = _RecordingSink()
    p = _provider([], sink=rec)
    p._session_id = "s"
    p._last_turn_id = {}
    p._primary_context = True
    p._max_turns = 6
    p._max_topics = 8
    queued = []
    p._enqueue_write = queued.append
    monkeypatch.setattr("hermes_librarian.provider._is_noise", lambda content, role: role == "assistant")
    p.sync_turn("a real user question", "ok")
    assert [q["role"] for q in queued] == ["user"]
    assert rec.calls == [("agent-a", "retain_drop", None, {"reason": "noise", "role": "assistant"})]


def test_non_primary_context_logs_retain_drop():
    rec = _RecordingSink()
    p = _provider([], sink=rec)
    p._primary_context = False
    p._enqueue_write({"type": "turn", "agent_identity": "agent-a", "content": "secret"})
    [(owner, action, _t, meta)] = rec.calls
    assert action == "retain_drop" and meta["reason"] == "non_primary_context"
    assert "secret" not in json.dumps(meta)


def test_hooks_are_safe_on_a_provider_built_without_init():
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)
    p._decide("recall_expose")
    assert p.decision_log_status()["enabled"] is False
    p._stop_decision_log()


def test_recall_hook_cannot_fail_recall_on_a_bare_provider():
    """Metadata is built inside the guard: missing attributes never reach the caller."""
    p = HermesLibrarianMemoryProvider.__new__(HermesLibrarianMemoryProvider)

    class Cfg:
        prefetch_timeout_s = 1.0

    p.config = Cfg()
    p._decisions = _RecordingSink()

    async def fake(_q):
        return "recall"

    p._aprefetch = fake
    p._loop = None
    assert p.prefetch("q") == "recall"
    assert p._decisions.calls[0][1] == "recall_expose"


def test_shutdown_stops_the_log_after_the_write_drain():
    """Codex review on PR 212: entries from writes that finish during the shutdown drain
    must still be logged, so the sink is stopped after the drain, not before."""
    import inspect

    src = inspect.getsource(HermesLibrarianMemoryProvider.shutdown)
    assert src.index("_drain_then_stop") < src.index("self._stop_decision_log()")
    assert src.index("self._stop_decision_log()") < src.index("live.stop")


# ---- owner pseudonyms: privacy fails closed --------------------------------------


@pytest.mark.asyncio
async def test_log_on_uses_a_pseudonymizer(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_LIBRARIAN_DECISION_KEY", raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    p = _provider([], decision_log=True)
    p._start_decision_log("postgres://unused")
    try:
        assert p._decisions is not None
        assert p._decisions.pseudonymizer is not None
        assert p._decisions.pseudonymizer.key_version == 1
        key_file = tmp_path / "hermes-librarian" / "decision_log.key"
        assert key_file.exists() and (key_file.stat().st_mode & 0o777) == 0o600
    finally:
        await p._decisions.aclose()


@pytest.mark.asyncio
async def test_no_key_means_no_log(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_LIBRARIAN_DECISION_KEY", "not-hex")
    p = _provider([], decision_log=True)
    p._start_decision_log("postgres://unused")
    assert p._decisions is None  # never falls back to raw owners
