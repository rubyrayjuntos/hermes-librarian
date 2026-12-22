"""PR 4a: matched real-store extraction jobs (rules/model/work).

(a) Identical seeded turns for two owners in one disposable migrated
PostgreSQL/pgvector/AGE database: core ExtractionEngine enqueue +
run_once (quantity_aggregate on, real local ONNX vectors) vs the
unchanged legacy extraction worker on the identical seed. Claims,
evidence, entities, aliases, turn entities, quantity rows, fact
vectors/stamps and job settlement are compared row-for-row modulo
owner/session/ids. Correction (lives_in Austin -> Denver) and alias
(Acme / Acme Corp) supersession and a third owner's isolation are
spot-checked so identical-empty cannot pass.

(b) Fence/retry/batch/model/work on the core engine: stale-fence
publish writes nothing, retry-then-succeed, attempts exhaustion to
failed, model batch accumulation/flush/pairing/standalone states,
model publish through a recorded-response double at the ModelFn seam
(external-service double, disclosed: grounding, memory-block
stripping, usage recording and publish are real), and work
capture -> extract -> verify against a real temporary git repo under
the allowlist. No simulated store or generated vectors.
"""
from __future__ import annotations

import subprocess
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan._extract_publish import publish_rules
from castellan._extraction import ExtractionEngine, _ExtractionSettings
from castellan.embedding import Embedder
from castellan.storage import _StorageContext
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.extraction_jobs import job_specs as legacy_job_specs
from hermes_librarian.extraction_worker import run_extraction_once as legacy_once
from hermes_librarian.store import Store

pytestmark = pytest.mark.integration


@pytest.fixture
def guarded_target(request, hermes_test_dsn):
    """Fail before migrations/writes unless this is an isolated test cluster."""
    import psycopg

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
    with psycopg.connect(
        host=parts.hostname, port=port, dbname="postgres",
        user=unquote(parts.username), password=unquote(parts.password),
        connect_timeout=5,
    ) as conn:
        names = conn.execute("SELECT datname FROM pg_database").fetchall()
    assert not any(name.startswith("hermes_memory") for (name,) in names)
    request.getfixturevalue("migrated_db")
    return hermes_test_dsn


async def _seed_turn(pool, owner, session, role, content, ts):
    # asyncpg encodes $5 as timestamptz and requires a datetime instance,
    # so the ISO-8601 fixture strings are parsed here (fixture-only fix;
    # the seeded values are unchanged).
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts)
    async with pool.acquire() as conn:
        return int(await conn.fetchval(
            "INSERT INTO conversations "
            "(agent_identity, session_id, role, content, ts, drain_status) "
            "VALUES ($1, $2, $3, $4, $5::timestamptz, 'complete') RETURNING id",
            owner, session, role, content, ts))


def _norm(rows):
    return [tuple(str(v) if isinstance(v, Decimal) else v for v in r.values())
            for r in rows]


async def _snapshot(pool, owner):
    async with pool.acquire() as conn:
        claims = await conn.fetch(
            "SELECT subject, verb, object, polarity, status, "
            "(valid_to IS NULL) AS current, vector_dims(fact_vec) AS dims, "
            "embed_model, amount, unit FROM claims WHERE owner = $1 "
            "ORDER BY subject, verb, object, status, current", owner)
        evidence = await conn.fetch(
            "SELECT extractor, extractor_version, state, act, speaker, "
            "subject_surface, verb, object_surface, polarity, "
            "event_time::date AS event_date FROM claim_evidence "
            "WHERE owner = $1 ORDER BY event_time, subject_surface, verb, "
            "object_surface, extractor", owner)
        entities = await conn.fetch(
            "SELECT name_norm, type, (merged_into IS NOT NULL) AS merged "
            "FROM entity WHERE owner = $1 ORDER BY name_norm, type", owner)
        aliases = await conn.fetch(
            "SELECT a.surface_norm, e.name_norm, a.source, a.state "
            "FROM entity_alias a JOIN entity e "
            "ON e.owner = a.owner AND e.id = a.entity_id "
            "WHERE a.owner = $1 ORDER BY a.surface_norm", owner)
        turn_entities = await conn.fetch(
            "SELECT t.surface, e.name_norm, count(*)::int AS n "
            "FROM turn_entity t JOIN entity e "
            "ON e.owner = t.owner AND e.id = t.entity_id "
            "WHERE t.owner = $1 GROUP BY t.surface, e.name_norm "
            "ORDER BY t.surface, e.name_norm", owner)
        quantities = await conn.fetch(
            "SELECT item_canon, count_value, amount, unit, currency, "
            "event_date, mention, state, extractor, extractor_version, "
            "slice_start, summary FROM quantity_span WHERE owner = $1 "
            "ORDER BY event_time, slice_start, item_canon", owner)
        jobs = await conn.fetch(
            "SELECT kind, status, attempts FROM durable_job WHERE owner = $1 "
            "ORDER BY kind, op_id", owner)
    return {
        "claims": _norm(claims), "evidence": _norm(evidence),
        "entities": _norm(entities), "aliases": _norm(aliases),
        "turn_entities": _norm(turn_entities),
        "quantities": _norm(quantities), "jobs": _norm(jobs),
    }


SEED = [
    ("2026-01-01T00:01:00+00:00", "Acme uses Postgres for the ledger service."),
    ("2026-01-01T00:02:00+00:00", "I live in Austin."),
    ("2026-01-03T00:03:00+00:00", "I spent $15 on coffee yesterday."),
    ("2026-01-04T00:04:00+00:00", "I moved to Denver."),
    ("2026-01-05T00:05:00+00:00", "Acme uses Atlas."),
    ("2026-01-06T00:06:00+00:00", "Acme Corp uses Atlas."),
]


async def test_core_rules_extraction_matches_legacy_worker(guarded_target, tmp_path):
    import asyncpg

    key = uuid4().hex[:12]
    core_owner, legacy_owner, bob = (f"pr4a-core-{key}", f"pr4a-legacy-{key}",
                                     f"pr4a-bob-{key}")
    embedder = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))
    pool = await asyncpg.create_pool(guarded_target, min_size=1, max_size=4)
    core_store = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    legacy_store = Store(pool, graph_name="hermes_knowledge",
                         embed_model="nomic-embed-text", embed_dim=768,
                         hnsw_ef_search=100)
    try:
        # --- core engine path ---
        engine = ExtractionEngine(
            core_store, embedder, _ExtractionSettings(quantity_aggregate=True))
        core_spans = []
        for ts, text in SEED:
            span_id = await _seed_turn(pool, core_owner, f"pr4a-{key}-core",
                                       "user", text, ts)
            core_spans.append(span_id)
            await engine.enqueue_for_turn(
                core_owner, f"pr4a-{key}-core", span_id,
                role="user", content=text, event_time=datetime.fromisoformat(ts))
        for _ in range(20):
            result = await engine.run_once()
            if result.finished == 0:
                break
        assert await core_store.record_alias_equation(
            core_spans[-1], "Acme", "Acme Corp")

        # --- legacy worker path, identical seed ---
        legacy_spans = []
        for ts, text in SEED:
            span_id = await _seed_turn(pool, legacy_owner, f"pr4a-{key}-legacy",
                                       "user", text, ts)
            legacy_spans.append(span_id)
            for kind, op_id, payload in legacy_job_specs(span_id):
                await legacy_store.job_add(
                    legacy_owner, kind, op_id, payload,
                    session_id=f"pr4a-{key}-legacy", event_time=datetime.fromisoformat(ts), priority=0)
        provider = SimpleNamespace(
            _outbox_owner="legacy-worker",
            config=HermesLibrarianConfig(quantity_aggregate=True))
        for _ in range(20):
            if await legacy_once(provider, legacy_store,
                                 embed=embedder.embed_texts, model=None) == 0:
                break
        assert await legacy_store.record_alias_equation(
            legacy_spans[-1], "Acme", "Acme Corp")

        # --- third owner: seeded, never enqueued (isolation) ---
        await _seed_turn(pool, bob, f"pr4a-{key}-bob", "user", SEED[0][1], SEED[0][0])

        core_snap = await _snapshot(pool, core_owner)
        legacy_snap = await _snapshot(pool, legacy_owner)
        assert core_snap == legacy_snap
        # Spot-checks: identical-empty cannot pass.
        assert core_snap["claims"] and core_snap["evidence"]
        assert core_snap["quantities"] and core_snap["entities"]
        current = {(r[0], r[1], r[2]) for r in core_snap["claims"] if r[5]}
        # First-person subjects canonicalize to "(self)" in published
        # claims (both engines agree; the matched snapshot above passed).
        assert ("(self)", "lives_in", "Denver") in current
        assert ("(self)", "lives_in", "Austin") not in current  # correction superseded
        atlas = [r for r in core_snap["claims"]
                 if r[1] == "uses" and r[2] == "Atlas" and r[5]]
        assert len(atlas) == 1  # alias equation merged Acme / Acme Corp
        coffee = [r for r in core_snap["quantities"] if r[0] == "coffee"]
        assert len(coffee) == 1 and coffee[0][2] == "15"
        assert str(coffee[0][5]) == "2026-01-02"  # yesterday vs 2026-01-03 anchor
        assert any(r[6] == 768 and r[7] == "nomic-embed-text"
                   for r in core_snap["claims"])  # fact vectors + stamps
        assert core_snap["jobs"] and all(
            r[1] == "done" and r[2] == 1 for r in core_snap["jobs"])
        bob_snap = await _snapshot(pool, bob)
        assert bob_snap["claims"] == [] and bob_snap["jobs"] == []
    finally:
        await pool.close()


async def test_core_fence_retry_batch_model_and_work(guarded_target, tmp_path):
    import asyncpg

    key = uuid4().hex[:12]
    owner = f"pr4a-fence-{key}"
    session = f"pr4a-{key}-main"
    embedder = Embedder("", "nomic-embed-text", cache_dir=str(tmp_path / "models"))
    pool = await asyncpg.create_pool(guarded_target, min_size=1, max_size=4)
    store = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    settings = _ExtractionSettings(
        extract_mode="rules_then_model", extract_url_configured=True,
        extract_model_configured=True, extract_assistant_replies=True,
        quantity_aggregate=True, work_capture=True,
        work_verify_repo_roots=(str(tmp_path),))
    engine = ExtractionEngine(store, embedder, settings, worker="pr4a-test")
    try:
        # --- stale fence publish writes nothing ---
        span_id = await _seed_turn(
            pool, owner, session, "user",
            "Acme uses Postgres for the ledger service.", "2026-01-01T00:01:00+00:00")
        await engine.enqueue_for_turn(owner, session, span_id, role="user",
                                      content="Acme uses Postgres for the ledger service.")
        [(job_id, fence, _)] = await store.job_claim(
            "extract_rules", "w1", 1, lease_s=60)
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE durable_job SET lease_expires_at = now() - interval '1 second' "
                "WHERE id = $1", job_id)
        [(_, fence2, _)] = await store.job_claim("extract_rules", "w2", 1, lease_s=60)
        assert fence2 == fence + 1
        async with pool.acquire() as conn:
            assert await publish_rules(conn, embedder.embed_texts, job_id, fence) == []
            assert await conn.fetchval(
                "SELECT count(*) FROM claim_evidence WHERE span_id = $1", span_id) == 0
            assert len(await publish_rules(
                conn, embedder.embed_texts, job_id, fence2)) == 1

        # --- retry then succeed (backoff elapsed simulated by SQL) ---
        span2 = await _seed_turn(
            pool, owner, f"{session}-retry", "user", "I live in Austin.",
            "2026-01-01T00:02:00+00:00")
        await engine.enqueue_for_turn(owner, f"{session}-retry", span2,
                                      role="user", content="I live in Austin.")
        calls = {"n": 0}

        async def flaky_embed(texts):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("embedder unavailable")
            return await embedder.embed_texts(texts)

        flaky = ExtractionEngine(store, flaky_embed, settings, worker="pr4a-test")
        result = await flaky.run_once()
        assert [o.status for o in result.outcomes
                if o.kind == "extract_rules"] == ["retry"]
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE durable_job SET next_attempt_at = now() - interval '1 second' "
                "WHERE owner = $1 AND kind = 'extract_rules' AND status = 'retryable'",
                owner)
        result = await flaky.run_once()
        assert result.rules == 1
        assert [o.status for o in result.outcomes
                if o.kind == "extract_rules"] == ["done"]

        # --- attempts exhaustion -> failed ---
        span3 = await _seed_turn(
            pool, owner, f"{session}-fail", "user", "I live in Denver.",
            "2026-01-01T00:03:00+00:00")
        await engine.enqueue_for_turn(owner, f"{session}-fail", span3,
                                      role="user", content="I live in Denver.")
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE durable_job SET attempts = 4 WHERE owner = $1 "
                "AND kind = 'extract_rules' AND status = 'pending'", owner)

        async def dead_embed(texts):
            raise RuntimeError("embedder down")

        dead = ExtractionEngine(store, dead_embed, settings, worker="pr4a-test")
        result = await dead.run_once()
        assert [o.status for o in result.outcomes
                if o.kind == "extract_rules"] == ["failed"]
        async with pool.acquire() as conn:
            assert await conn.fetchval(
                "SELECT status FROM durable_job WHERE owner = $1 "
                "AND kind = 'extract_rules' AND session_id = $2",
                owner, f"{session}-fail") == "failed"

        # --- model batch accumulation / pairing / standalone / flush ---
        batch_session = f"{session}-batch"
        user_texts = [
            "Acme uses Postgres while Nightingale watches the whole "
            "ledger cluster every night.",
            "The Zyzzogeton key lives under the blue pot near the garden gate.",
            "Nightingale handles the nightly backup rotation for the whole cluster.",
        ]
        user_spans = []
        for i, text in enumerate(user_texts):
            sid = await _seed_turn(pool, owner, batch_session, "user", text,
                                   f"2026-01-02T00:0{i}:00+00:00")
            user_spans.append(sid)
            await engine.enqueue_for_turn(owner, batch_session, sid,
                                          role="user", content=text)
        assistant_text = ("<memory>I live in Paris.</memory> Noted, the "
                          "Zyzzogeton key location is recorded for later.")
        assistant_span = await _seed_turn(
            pool, owner, batch_session, "assistant", assistant_text,
            "2026-01-02T00:05:00+00:00")
        await engine.enqueue_for_turn(
            owner, batch_session, assistant_span, role="assistant",
            content=assistant_text, previous_conversation_id=user_spans[1])
        orphan_text = "The orphan reply mentions the Zyzzogeton key again here."
        orphan_span = await _seed_turn(
            pool, owner, batch_session, "assistant", orphan_text,
            "2026-01-02T00:06:00+00:00")
        await engine.enqueue_for_turn(owner, batch_session, orphan_span,
                                      role="assistant", content=orphan_text)
        async with pool.acquire() as conn:
            batches = await conn.fetch(
                "SELECT payload FROM durable_job WHERE owner = $1 "
                "AND kind = 'extract_model' AND session_id = $2 ORDER BY id",
                owner, batch_session)
        payloads = [dict(r["payload"]) if not isinstance(r["payload"], str)
                    else __import__("json").loads(r["payload"]) for r in batches]
        span_sets = [set(p["span_ids"]) for p in payloads]
        assert set(user_spans) | {assistant_span} in span_sets  # paired, accumulated
        assert {orphan_span} in span_sets  # standalone never merges
        flushed = await engine.flush_session(owner, batch_session)
        assert flushed["flushed"] >= 2

        # --- model publish via recorded-response double at ModelFn seam ---
        seen_texts = []

        def recorded_model(batch):
            seen_texts.extend(t["text"] for t in batch.turns)
            claims = []
            for turn in batch.turns:
                if "Acme uses Postgres" in turn["text"]:
                    claims.append({
                        "span_id": turn["span_id"], "subject": "Acme",
                        "verb": "uses", "object": "Postgres",
                        "polarity": "positive"})
                    claims.append({  # ungrounded: must be filtered
                        "span_id": turn["span_id"], "subject": "Nobody",
                        "verb": "uses", "object": "Mars",
                        "polarity": "positive"})
            return {"claims": claims,
                    "_usage": {"prompt_tokens": 11, "completion_tokens": 7}}

        model_engine = ExtractionEngine(store, embedder, settings,
                                        model=recorded_model, worker="pr4a-test")
        for _ in range(30):
            result = await model_engine.run_once()
            if result.finished == 0:
                break
        assert seen_texts and all("Paris" not in t for t in seen_texts), \
            "injected memory block must be stripped before model extraction"
        async with pool.acquire() as conn:
            model_ev = await conn.fetch(
                "SELECT state FROM claim_evidence WHERE owner = $1 "
                "AND extractor = 'model'", owner)
            assert model_ev and all(r["state"] == "live" for r in model_ev)
            assert await conn.fetchval(
                "SELECT count(*) FROM claims WHERE owner = $1 "
                "AND object ILIKE '%Paris%'", owner) == 0
            usage = await conn.fetch(
                "SELECT payload->'usage' AS usage FROM durable_job "
                "WHERE owner = $1 AND kind = 'extract_model' AND status = 'done'",
                owner)
            assert usage
            total_calls = sum(
                (r["usage"] if isinstance(r["usage"], dict)
                 else __import__("json").loads(r["usage"]))["calls"]
                for r in usage)
            assert total_calls >= 1

        # --- work capture -> extract -> verify vs real temp git repo ---
        repo = tmp_path / "repo"
        repo.mkdir()
        (repo / "parser.py").write_text("print('fixed')\n")
        git_env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
                   "PATH": "/usr/bin:/bin"}
        subprocess.run(["git", "init", "-q", str(repo)], check=True, env=git_env)
        subprocess.run(["git", "-C", str(repo), "add", "parser.py"],
                       check=True, env=git_env)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "fix parser"],
                       check=True, env=git_env)
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                             check=True, env=git_env,
                             capture_output=True, text=True).stdout.strip()

        work_session = f"{session}-work"
        ask = await _seed_turn(pool, owner, work_session, "user",
                               "Fix the parser please.", "2026-01-03T00:01:00+00:00")
        outcome_span = await _seed_turn(
            pool, owner, work_session, "assistant",
            "Parser fixed and the test suite passes.", "2026-01-03T00:02:00+00:00")
        await _seed_turn(pool, owner, work_session, "user",
                         "Confirmed — that works.", "2026-01-03T00:03:00+00:00")
        inserted = await store.work_event_capture_batch([{
            "owner": owner, "session_id": work_session, "span_id": outcome_span,
            "source_event_id": f"{key}-evt-1", "tool": "shell", "status_code": 0,
            "summary": "pytest passed", "content_hash": None, "refs": {},
        }])
        assert inserted == 1
        work_settings = _ExtractionSettings(
            work_capture=True, work_verify_repo_roots=(str(repo),))
        work_engine = ExtractionEngine(
            store, embedder, work_settings, worker="pr4a-test",
            hmac_key=b"\x01" * 32)
        flushed = await work_engine.flush_session(owner, work_session)
        assert flushed["work_jobs"] == 2  # ask segment + verdict segment
        for _ in range(10):
            if (await work_engine.run_once()).finished == 0:
                break
        topic = f"session:{work_session}:{ask}"
        async with pool.acquire() as conn:
            item = await conn.fetchrow(
                "SELECT id, status, ask_summary, outcome_summary FROM work_item "
                "WHERE owner = $1 AND topic_key = $2", owner, topic)
            assert item is not None and item["status"] == "done"
            assert "Fix the parser" in item["ask_summary"]
            assert "unconfirmed" not in (item["outcome_summary"] or "")
            item_id = int(item["id"])
            for kind, ref, repo_ref in [
                    ("file", "parser.py", str(repo)),
                    ("commit", sha, str(repo)),
                    ("pr", "123", str(repo)),
                    ("file", "passwd", "/etc")]:  # not allowlisted
                await conn.execute(
                    "INSERT INTO work_artifact (owner, work_item_id, kind, ref, repo) "
                    "VALUES ($1, $2, $3, $4, $5)",
                    owner, item_id, kind, ref, repo_ref)
        verified, skipped = await store.verify_work_artifacts(
            owner, item_id, [str(repo)], b"\x01" * 32)
        assert (verified, skipped) == (2, 2)  # file + commit checked; pr + /etc not
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT kind, repo, exists_now, content_hash, verified_at "
                "FROM work_artifact WHERE owner = $1 AND work_item_id = $2 "
                "ORDER BY id", owner, item_id)
            assert rows[0]["exists_now"] is True and rows[0]["content_hash"]
            assert rows[1]["exists_now"] is True
            assert rows[2]["verified_at"] is None  # pr: never silently passed
            assert rows[3]["verified_at"] is None  # outside allowlist
        # Re-flush same range: op_id idempotency, no duplicate item.
        await work_engine.flush_session(owner, work_session)
        for _ in range(10):
            if (await work_engine.run_once()).finished == 0:
                break
        async with pool.acquire() as conn:
            assert await conn.fetchval(
                "SELECT count(*) FROM work_item WHERE owner = $1 AND topic_key = $2",
                owner, topic) == 1
    finally:
        await pool.close()
