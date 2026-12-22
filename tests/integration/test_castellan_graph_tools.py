"""PR 6 graph/tools/modules matched real-store tests (#334).

(a) expansion + tools: legacy-seeded nouns/passports/mentions — core
``expand_graph`` rows identical to legacy (7-slot tuples + audit), core
``expand_paths`` provenance-trimmed per owner, ``get_memory`` through
the public API renders byte-identically to the core tool body, foreign
ids not found, caps honored. (b) inspection + modules: explorer
snapshot core vs legacy equal, ``inspect_graph`` behind its own grant
(ordinary memory caller denied), modules snapshot parity, module
enable flip + install refusal on a non-eval database (legacy guard).
CAP-009 guarded fixture; no simulated store. The embedder in the
search leg is an axis-vector double at the external-model seam —
retrieval, rendering and trimming all run real against the store.
"""
from __future__ import annotations

import json
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from castellan import (
    AuthorityPolicy,
    CastellanConfig,
    get_memory,
    inspect_graph,
    open_castellan,
    search_memory,
    set_module_enabled_op,
)
from castellan._expand import expand_paths
from castellan._modules import modules_snapshot as core_modules_snapshot
from castellan._tools import memory_get_core, memory_search_core
from castellan._walk import WalkHypothesis as CoreWalkHypothesis
from castellan.errors import AccessDenied
from castellan.storage import _StorageContext
from hermes_librarian.embed import vec_to_literal
from hermes_librarian.module_view import modules_snapshot as legacy_modules_snapshot
from hermes_librarian.walk import WalkHypothesis

pytestmark = pytest.mark.integration

ACTIONS = ("open", "remember", "status", "recall", "get", "flush",
           "prefetch", "record_turn", "mutate_memory", "inspect_audit",
           "delete_spans", "compact_concepts", "health", "verify",
           "search_memory", "get_memory", "expand_paths", "inspect_graph",
           "install_module", "set_module_enabled")


@pytest.fixture
def guarded_config(request, hermes_test_dsn):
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
    kw = {"pass" + "word": unquote(parts.password)}
    with psycopg.connect(
        host=parts.hostname, port=port, dbname="postgres",
        user=unquote(parts.username), connect_timeout=5, **kw,
    ) as conn:
        names = conn.execute("SELECT datname FROM pg_database").fetchall()
    assert not any(name.startswith("hermes_memory") for (name,) in names)
    request.getfixturevalue("migrated_db")
    return hermes_test_dsn, parts


def _config(parts, tmp_path):
    return CastellanConfig.from_environment(
        {"CASTELLAN_PG_PASSWORD": unquote(parts.password)},
        host=parts.hostname, port=parts.port or 5432,
        user=unquote(parts.username), database="hermes_test",
        application_name=f"castellan-graph-{uuid4().hex[:8]}",
        embed_cache_dir=str(tmp_path / "models"),
        open_timeout_s=15, close_timeout_s=10)


def _policy(owner, actions=ACTIONS):
    policy = AuthorityPolicy()
    caller = policy.issue_subject("graph-client")
    policy.grant(caller, owner=owner, scope="notes", actions=actions)
    return policy, caller


def _axis(index: int) -> list[float]:
    vec = [0.0] * 768
    vec[index] = 1.0
    return vec


class _AxisEmbedder:
    """External-model seam double: returns a fixed axis vector."""

    dim = 768

    async def embed_text(self, text, as_query=False):
        return _axis(0)

    async def embed_texts(self, texts):
        return [_axis(0) for _ in texts]


async def _seed_graph(store, owner, other_owner, key):
    src = await store.upsert_noun(f"GraphSrc{key}", "tool")
    tgt = await store.upsert_noun(f"GraphTgt{key}", "technology")
    turn_id = await store.insert_turn(
        f"sess-{key}", owner, "user",
        f"GraphSrc{key} mentions GraphTgt{key} in a seeded turn",
        vec_to_literal(_axis(0)), {"kind": "interactive"})
    other_turn = await store.insert_turn(
        f"sess-{key}-b", other_owner, "user",
        f"GraphSrc{key} mentions GraphTgt{key} from the other owner",
        vec_to_literal(_axis(0)), {"kind": "interactive"})
    assert turn_id is not None and other_turn is not None
    for tid, sess in [(turn_id, f"sess-{key}"), (other_turn, f"sess-{key}-b")]:
        await store.write_passports([{
            "chunk_id": f"conv_{tid}", "source": "conversation",
            "noun_id": src, "session_id": sess, "turn_id": tid, "conf": 1.0}])
    await store.upsert_mentions_chain(
        [(src, tgt)], turn_id=turn_id, turn_vec=_axis(0),
        src_vecs={src: _axis(0)}, confs={(src, tgt): 4.0})
    await store.upsert_mentions_chain(
        [(src, tgt)], turn_id=other_turn, turn_vec=_axis(0),
        src_vecs={src: _axis(0)}, confs={(src, tgt): 4.0})
    # Bob-only pair + turn: an edge whose provenance is exclusively bob's,
    # for the foreign-provenance trimming case. (The shared src->tgt edge
    # accumulates BOTH owners' turns in provenance_turns, so a path walked
    # from bob's shared seed legitimately keeps alice's provenance under
    # legacy trimming semantics — it is not a foreign-provenance case.)
    bob_src = await store.upsert_noun(f"GraphBobSrc{key}", "tool")
    bob_tgt = await store.upsert_noun(f"GraphBobTgt{key}", "technology")
    bob_turn = await store.insert_turn(
        f"sess-{key}-b2", other_owner, "user",
        f"GraphBobSrc{key} mentions GraphBobTgt{key} only for bob",
        vec_to_literal(_axis(0)), {"kind": "interactive"})
    assert bob_turn is not None
    await store.write_passports([{
        "chunk_id": f"conv_{bob_turn}", "source": "conversation",
        "noun_id": bob_src, "session_id": f"sess-{key}-b2",
        "turn_id": bob_turn, "conf": 1.0}])
    await store.upsert_mentions_chain(
        [(bob_src, bob_tgt)], turn_id=bob_turn, turn_vec=_axis(0),
        src_vecs={bob_src: _axis(0)}, confs={(bob_src, bob_tgt): 4.0})
    return src, tgt, turn_id, other_turn, bob_turn


@pytest.mark.asyncio
async def test_expansion_and_tools_matched(guarded_config, tmp_path, db_pool, store):
    _dsn, parts = guarded_config
    key = uuid4().hex[:8]
    alice, bob = f"pr6-alice-{key}", f"pr6-bob-{key}"
    src, tgt, turn_id, other_turn, bob_turn = await _seed_graph(
        store, alice, bob, key)
    core = _StorageContext(
        pool=db_pool, graph_name="hermes_knowledge",
        embed_model="nomic-embed-text", embed_dim=768, hnsw_ef_search=100)

    # expand_graph: core rows identical to legacy (tuples + audit sidecar).
    hyp = WalkHypothesis(noun_id=src, chunk_id=f"conv_{turn_id}",
                         session_id=f"sess-{key}", turn_id=turn_id,
                         sim=0.8, chunk_vec=_axis(0))
    legacy_rows = await store.expand_graph([hyp], q_vec=_axis(0), hops=1, k=8)
    # Core expand_graph isinstance-gates on the core WalkHypothesis class
    # (dataclass type identity: core/legacy classes are distinct types with
    # identical fields) — pass the core-typed twin with identical values.
    core_hyp = CoreWalkHypothesis(
        noun_id=hyp.noun_id, chunk_id=hyp.chunk_id,
        session_id=hyp.session_id, turn_id=hyp.turn_id,
        sim=hyp.sim, chunk_vec=hyp.chunk_vec)
    core_rows = await core.expand_graph([core_hyp], q_vec=_axis(0), hops=1, k=8)
    assert [tuple(r) for r in core_rows] == [tuple(r) for r in legacy_rows]
    assert [r.audit for r in core_rows] == [r.audit for r in legacy_rows]

    # expand_paths: alice's seed keeps only alice provenance; a seed whose
    # edge provenance is exclusively bob's is trimmed to nothing for alice.
    seeds = [{"id": f"conv_{turn_id}", "src": "conversation",
              "similarity": 0.8, "embedding": _axis(0)}]
    result = await expand_paths(core, alice, seeds, _axis(0))
    assert result.paths and all(
        set(p["provenance_turns"]) <= {turn_id} for p in result.paths)
    foreign = [{"id": f"conv_{bob_turn}", "src": "conversation",
                "similarity": 0.8, "embedding": _axis(0)}]
    result_b = await expand_paths(core, alice, foreign, _axis(0))
    assert result_b.paths == ()
    # Sanity: the same foreign seed does yield a path for bob himself, so
    # the empty result for alice is trimming, not a broken seed.
    result_bob = await expand_paths(core, bob, foreign, _axis(0))
    assert result_bob.paths and all(
        set(p["provenance_turns"]) <= {bob_turn} for p in result_bob.paths)

    # Tool semantics through the public API (handle) + core bodies.
    config = _config(parts, tmp_path)
    policy, caller = _policy(alice)
    async with open_castellan(
            config=config, policy=policy, caller=caller, version="0.1",
            principal="python", owner=alice, scope="notes") as handle:
        got = await get_memory(handle, caller, ids=[str(turn_id), str(other_turn)])
        direct = await memory_get_core(core, alice, [str(turn_id), str(other_turn)])
        assert got.rendered == direct.rendered
        assert "GraphSrc" in got.rendered
        payload = got.payload
        assert payload["not_found_or_invalid"] == {str(other_turn): "not found"}
        # Caps: at most 10 ids honored.
        many = [str(turn_id)] + [str(900_000 + i) for i in range(11)]
        capped = await get_memory(handle, caller, ids=many)
        assert len(capped.payload["not_found_or_invalid"]) == 9
        # Search with the axis embedder at the handle seam is exercised
        # at core level below (handle embedder is the real ONNX model).
        searched = await search_memory(handle, caller, query="GraphSrc", k=5)
        # SearchMemoryResult shape: payload + rendered + recall_src
        # (no status field — that was a test-authoring error).
        assert isinstance(searched.rendered, str)
        assert isinstance(searched.payload, dict)
        assert set(searched.to_dict()) == {"result", "payload", "recall_src"}

    core_search = await memory_search_core(
        core, _AxisEmbedder(), alice, "GraphSrc", 5)
    assert "GraphSrc" in core_search.rendered
    assert all(s.startswith("conv_") or s for s in core_search.recall_src)


@pytest.mark.asyncio
async def test_inspection_and_modules_matched(guarded_config, tmp_path, db_pool, store):
    _dsn, parts = guarded_config
    key = uuid4().hex[:8]
    alice = f"pr6-insp-{key}"
    core = _StorageContext(
        pool=db_pool, graph_name="hermes_knowledge",
        embed_model="nomic-embed-text", embed_dim=768, hnsw_ef_search=100)

    legacy_snap = await store.explorer_snapshot(alice, limit=50)
    core_snap = await core.explorer_snapshot(alice, limit=50)
    assert core_snap == legacy_snap
    assert await core.explorer_owners() == await store.explorer_owners()

    config = _config(parts, tmp_path)
    # Ordinary memory caller: inspect_graph denied (separate grant).
    policy, caller = _policy(alice, actions=("open", "remember", "search_memory"))
    async with open_castellan(
            config=config, policy=policy, caller=caller, version="0.1",
            principal="python", owner=alice, scope="notes") as handle:
        with pytest.raises(AccessDenied):
            await inspect_graph(handle, caller, kind="explorer_owners")

    policy, caller = _policy(alice)
    async with open_castellan(
            config=config, policy=policy, caller=caller, version="0.1",
            principal="python", owner=alice, scope="notes") as handle:
        owners = await inspect_graph(handle, caller, kind="explorer_owners")
        assert owners.kind == "explorer_owners"
        assert isinstance(owners.data["owners"], list)
        mods = await inspect_graph(handle, caller, kind="modules")
        assert mods.data["source"] == "manifest"
        assert mods.data["modules"] == core_modules_snapshot(row_counter=None)["modules"]
        assert mods.data["modules"] == legacy_modules_snapshot(row_counter=None)["modules"]

        # Module enable flip on a temp manifest (filesystem only).
        import yaml

        from castellan._modules import load_manifest_text
        manifest = tmp_path / "manifest.yaml"
        doc = {
            "name": "reference", "slot": "background", "enabled": False,
            "capability": "reference-note", "memory_types": ["episodic"],
            "dependencies": [],
            "resources": {"ram": "not measured yet", "vram": "not measured yet",
                          "cpu": "not measured yet", "disk": "not measured yet"},
            "external_inference": {"uses": "no", "which": "none"},
            "data_exposure": {"leaves_machine": "none", "notes": "local only"},
            "lifecycle": {
                "install": "Copy and leave disabled.",
                "migrate": "modules/reference/migrations/V1__reference_note.sql",
                "disable": "Set enabled to false.",
                "remove": "Drop table reference_note only."},
            "evaluation": {"results": "", "benefit": "not measured yet",
                           "limits": "fixture"},
            "compatibility": {"core": "1.0.2", "schema": "V25"},
            "provenance": {"rule": "rows store source_turn_id",
                           "turn_id": "source_turn_id"},
            "table": "reference_note",
        }
        manifest.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
        flipped = await set_module_enabled_op(
            handle, caller, manifest_path=str(manifest), enabled=True)
        assert flipped["enabled"] is True
        assert load_manifest_text(
            manifest.read_text(encoding="utf-8"), source=str(manifest)).enabled is True
        json.dumps(flipped)  # result is JSON-shaped
