"""PR 6 differential property tests (#334): walk scoring, expansion
trimming, manifest validation, module payload counts, span-ref parsing
and tool caps — core vs legacy, identical inputs, identical outputs.
"""
from __future__ import annotations

import asyncio

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from castellan._expand import _ExpandSettings, expand_paths, owner_scoped_paths
from castellan._modules import (
    ManifestError,
    load_manifest_text,
    module_count_sql,
    module_payload,
)
from castellan._rendering import parse_span_ref as core_parse_span_ref
from castellan._tools import MEMORY_GET_MAX_IDS, MEMORY_SEARCH_MAX_K
from castellan._walk import (
    WalkRow,
)
from castellan._walk import beam_score as core_beam
from castellan._walk import clamp_cos as core_clamp
from castellan._walk import consensus_decay as core_decay
from castellan._walk import parse_embedding as core_parse_embedding
from castellan._walk import provenance_boost as core_boost
from hermes_librarian.provider_helpers import parse_span_ref as legacy_parse_span_ref
from hermes_librarian.walk import beam_score as legacy_beam
from hermes_librarian.walk import clamp_cos as legacy_clamp
from hermes_librarian.walk import consensus_decay as legacy_decay
from hermes_librarian.walk import parse_embedding as legacy_parse_embedding
from hermes_librarian.walk import provenance_boost as legacy_boost

pytestmark = pytest.mark.property

_floats = st.floats(min_value=-2.0, max_value=2.0, allow_nan=False, allow_infinity=False)
_unit = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)


@settings(max_examples=200, deadline=None)
@given(sim=_unit, src=_unit, tgt=_unit, prov=st.sampled_from([0.0, 1.0]),
       decay=_unit, mag=_floats)
def test_beam_score_differential(sim, src, tgt, prov, decay, mag):
    assert core_beam(sim=sim, src_align=src, tgt_align=tgt, prov_boost=prov,
                     decay=decay, magnitude=mag) == legacy_beam(
        sim=sim, src_align=src, tgt_align=tgt, prov_boost=prov,
        decay=decay, magnitude=mag)


@settings(max_examples=200, deadline=None)
@given(empty=st.booleans(), local=_floats, query=_floats,
       hop=st.integers(min_value=0, max_value=4), lam=_unit)
def test_consensus_decay_differential(empty, local, query, hop, lam):
    assert core_decay(empty_incident=empty, local_dir=local, query_dir=query,
                      hop=hop, lam=lam) == legacy_decay(
        empty_incident=empty, local_dir=local, query_dir=query, hop=hop, lam=lam)


@settings(max_examples=200, deadline=None)
@given(x=_floats, tid=st.integers(min_value=0, max_value=10_000),
       turns=st.lists(st.integers(min_value=0, max_value=10_000), max_size=8))
def test_clamp_boost_parse_differential(x, tid, turns):
    assert core_clamp(x) == legacy_clamp(x)
    assert core_boost(tid, turns) == legacy_boost(tid, turns)
    raw = "[" + ", ".join(str(v) for v in turns) + "]"
    assert core_parse_embedding(raw) == legacy_parse_embedding(raw)


@settings(max_examples=200, deadline=None)
@given(raw=st.one_of(st.integers(), st.text(max_size=24),
                     st.sampled_from(["12", "mem:7", "doc:abc-1", "conv_3",
                                      "mem:", "doc:", "x:1", " 42 "])))
def test_span_ref_parse_differential(raw):
    assert core_parse_span_ref(raw) == legacy_parse_span_ref(raw)


class _FakeExpandStore:
    def __init__(self, owned):
        self._owned = set(owned)

    async def owned_turn_ids(self, ids, owner):
        return {i for i in ids if i in self._owned}

    async def passports_for_conversations(self, conv_ids):
        return [{
            "noun_id": 11, "chunk_id": f"conv_{conv_ids[0]}",
            "session_id": "s1", "turn_id": conv_ids[0],
        }]

    async def expand_graph(self, hypotheses, *, q_vec, hops, k):
        row = WalkRow(
            ({"id": "11", "name": "Alpha", "label": "Noun"}, "mentions",
             {"id": "12", "name": "Beta", "label": "Noun"},
             4.0, 0.9, 0.8, 0.7),
            audit={"session_id": "s1", "turn_id": hypotheses[0].turn_id,
                   "chunk_id": hypotheses[0].chunk_id, "hop": 1,
                   "provenance_turns": [101, 202]})
        return [row]


@settings(max_examples=200, deadline=None)
@given(owned=st.lists(st.sampled_from([101, 202]), unique=True))
def test_owner_scoped_paths_trimming(owned):
    paths = [{"provenance_turns": [101, 202], "triple": "t"}]
    out = asyncio.run(owner_scoped_paths(_FakeExpandStore(owned), "alice", paths))
    if not owned:
        assert out == []
    else:
        assert out[0]["provenance_turns"] == [t for t in (101, 202) if t in set(owned)]
    # Legacy falsy-owner branch: untrimmed (unreachable via the API).
    assert asyncio.run(owner_scoped_paths(_FakeExpandStore(set()), "", paths)) == paths


def test_expand_paths_end_to_end_fake_store():
    store = _FakeExpandStore({101})
    seeds = [{"id": "conv_55", "src": "conversation", "similarity": 0.8,
              "embedding": [1.0, 0.0]}]
    result = asyncio.run(expand_paths(store, "alice", seeds, [1.0, 0.0]))
    assert result.hypotheses == 1 and result.walk_rows == 1
    assert len(result.paths) == 1
    assert result.paths[0]["provenance_turns"] == [101]
    assert result.paths[0]["triple"].startswith("[Noun Alpha] -mentions-> [Noun Beta]")
    # Foreign-only provenance: trimmed to nothing.
    result = asyncio.run(expand_paths(_FakeExpandStore(set()), "alice", seeds, [1.0, 0.0]))
    assert result.paths == ()
    assert _ExpandSettings().max_paths == 16


_DOC = {
    "name": "reference",
    "slot": "background",
    "enabled": False,
    "capability": "reference-note",
    "memory_types": ["episodic"],
    "dependencies": [],
    "resources": {"ram": "not measured yet", "vram": "not measured yet",
                  "cpu": "not measured yet", "disk": "not measured yet"},
    "external_inference": {"uses": "no", "which": "none"},
    "data_exposure": {"leaves_machine": "none",
                      "notes": "This module does not send text off the machine."},
    "lifecycle": {
        "install": "Copy modules/reference and leave enabled false.",
        "migrate": "modules/reference/migrations/V1__reference_note.sql",
        "disable": "Set enabled to false. Stored conversations stay.",
        "remove": "Drop table reference_note only.",
    },
    "evaluation": {"results": "", "benefit": "not measured yet",
                   "limits": "A copyable fixture."},
    "compatibility": {"core": "1.0.2", "schema": "V25"},
    "provenance": {"rule": "Each row stores source_turn_id.",
                   "turn_id": "source_turn_id"},
    "table": "reference_note",
}


def _valid_text() -> str:
    import yaml

    return yaml.safe_dump(_DOC, sort_keys=False)


_VALID = _valid_text()


def test_manifest_corpus_differential():
    from hermes_librarian.module_manifest import (
        load_manifest_text as legacy_load,
    )

    core = load_manifest_text(_VALID, source="core.yaml")
    legacy = legacy_load(_VALID, source="legacy.yaml")
    assert core.name == legacy.name == "reference"
    assert core.table == legacy.table == "reference_note"
    assert core.enabled is False and legacy.enabled is False
    for bad in ["", "name: [unclosed", "name: Demo_Bad\n", "slot: nowhere\n"]:
        with pytest.raises(ManifestError):
            load_manifest_text(bad, source="bad.yaml")
        with pytest.raises(Exception):
            legacy_load(bad, source="bad.yaml")


def test_module_payload_counts_and_sql():
    module = load_manifest_text(_VALID, source="core.yaml")
    from hermes_librarian.module_view import module_payload as legacy_payload

    payload = module_payload(module, row_counter=lambda m: 42)
    # Disabled module: legacy counts nothing ("module is off").
    assert payload["row_count"] is None
    assert payload["row_count_note"] == "module is off"
    assert payload == legacy_payload(module, row_counter=lambda m: 42)
    assert module_count_sql("reference_note") == 'SELECT count(*)::bigint FROM public."reference_note"'
    with pytest.raises(ValueError):
        module_count_sql("Bad Table")


def test_tool_caps_are_legacy_config_defaults():
    assert MEMORY_GET_MAX_IDS == 10
    assert MEMORY_SEARCH_MAX_K == 10
