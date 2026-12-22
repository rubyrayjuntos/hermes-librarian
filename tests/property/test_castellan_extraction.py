"""PR 4a: differential properties of extracted extraction jobs.

Settings defaults/validation, model-enqueue gating, grounded-claims
filtering, quantity extraction, response-format construction and
work-status classification are compared against the unchanged legacy
implementations. Matched real-store behavior is the integration test.
Legacy worker/config/store stay untouched.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from castellan import _extraction as core
from castellan import _model_extract as core_model
from castellan import _quantities as core_q
from castellan import _work_status as core_work
from castellan._extraction_jobs import should_enqueue_model as core_gate
from hermes_librarian import model_extract as legacy_model
from hermes_librarian import quantities as legacy_q
from hermes_librarian import work_status as legacy_work
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.extract_model_client import response_format_for as legacy_rf
from hermes_librarian.extraction_jobs import should_enqueue_model as legacy_gate

WORDS = st.sampled_from([
    "Acme", "uses", "Postgres", "I", "spent", "$15", "coffee", "ok",
    "thanks", "the", "budget", "is", "$500", "moved", "to", "Austin",
    "```", "code", "https://example.com/x", "heartbeat", "NO_REPLY",
    "hello", "world", "project", "Librarian", ".", ",", "?", "!",
    "confirmed", "broken", "never", "mind", "three", "times", "hours",
    "yesterday", "rent", "paid", "ran", "Denver", "live", "in",
])


def test_settings_defaults_match_legacy_config():
    cfg = HermesLibrarianConfig()
    s = core._ExtractionSettings()
    assert s.extract_mode == cfg.extract_mode == "rules_only"
    assert s.extract_model_schema == cfg.extract_model_schema == "json_object"
    assert s.extract_timeout_s == cfg.extract_timeout_s == 60.0
    assert s.extract_assistant_replies == cfg.extract_assistant_replies is False
    assert s.quantity_aggregate == cfg.quantity_aggregate is False
    assert s.work_capture == cfg.work_capture is False
    assert list(s.work_verify_repo_roots) == list(cfg.work_verify_repo_roots) == []
    # Model endpoint/model strings stay host-side: only booleans cross.
    assert s.extract_url_configured is False
    assert s.extract_model_configured is False
    assert cfg.extract_url == "" and cfg.extract_model == ""


@given(st.sampled_from(["rules_only", "rules_then_model", "bogus", ""]),
       st.sampled_from(["json_object", "json_schema", "bogus", ""]))
@settings(max_examples=200)
def test_settings_validation_mirrors_legacy(mode, schema):
    if mode in ("rules_only", "rules_then_model") and schema in (
            "json_object", "json_schema"):
        s = core._ExtractionSettings(extract_mode=mode,
                                     extract_model_schema=schema)
        assert (s.extract_mode, s.extract_model_schema) == (mode, schema)
    else:
        with pytest.raises(ValueError, match="invalid extract_"):
            core._ExtractionSettings(extract_mode=mode,
                                     extract_model_schema=schema)


@given(st.lists(WORDS, max_size=18).map(" ".join),
       st.lists(st.lists(WORDS, max_size=10).map(" ".join), max_size=3))
@settings(max_examples=200)
def test_should_enqueue_model_matches_legacy(text, recent):
    assert core_gate(text, recent) == legacy_gate(text, recent)


CLAIM = st.fixed_dictionaries({
    "subject": st.sampled_from(["I", "Acme", "you", "we", "the user",
                                "Postgres", "Austin", "Nobody", ""]),
    "verb": st.sampled_from(["uses", "lives_in", "works_for", "bogus"]),
    "object": st.sampled_from(["Postgres", "Austin", "Acme", "Denver",
                               "Nowhere", ""]),
    "polarity": st.sampled_from(["positive", "negative", "maybe"]),
})


@given(st.lists(WORDS, max_size=16).map(" ".join),
       st.lists(CLAIM, max_size=4),
       st.sampled_from(["user", "assistant"]))
@settings(max_examples=200)
def test_grounded_claims_matches_legacy(turn, claims, speaker):
    verbs = {"uses", "lives_in", "works_for"}
    raw = {"claims": claims}
    assert core_model.grounded_claims(
        raw, turn, [], verbs, speaker=speaker) == legacy_model.grounded_claims(
        raw, turn, [], verbs, speaker=speaker)


# Collision-rich quantity text: money/count/duration/state/hedges/recaps
# in one turn, where taken-span bookkeeping decides what survives.
QTY = st.sampled_from([
    "I spent $15 on coffee", "I paid $500 for rent", "ran 3 times",
    "worked 2 hours", "my budget is $500", "maybe I spent $20 on tea",
    "I spent $15 on coffee again", "twice", "half an hour",
    "1 and a half hours", "three times now", "in total $40",
    "I did not spend $9 on gum", "yesterday", "last monday",
    "on 2026-01-03", "each $5", "per day", "30 minutes",
    "I have 4 bikes", "the total is $1,250.50", "once",
])


@given(st.lists(QTY, min_size=1, max_size=4).map(". ".join))
@settings(max_examples=200)
def test_extract_quantities_matches_legacy(text):
    anchor = datetime(2026, 1, 5, tzinfo=timezone.utc)
    assert core_q.extract_quantities(text, anchor=anchor) == \
        legacy_q.extract_quantities(text, anchor=anchor)


@given(st.sampled_from(["json_object", "json_schema", "bogus", ""]),
       st.sets(st.sampled_from(["uses", "lives_in", "works_for", "is"]),
               max_size=4))
@settings(max_examples=200)
def test_response_format_matches_legacy(mode, verbs):
    if mode in ("json_object", "json_schema"):
        assert core_model.response_format_for(mode, verbs) == legacy_rf(mode, verbs)
    else:
        with pytest.raises(ValueError, match="invalid extract_model_schema"):
            core_model.response_format_for(mode, verbs)
        with pytest.raises(ValueError, match="invalid extract_model_schema"):
            legacy_rf(mode, verbs)


@given(st.lists(WORDS, max_size=14).map(" ".join),
       st.lists(st.one_of(st.none(), st.integers(-2, 2)), max_size=4))
@settings(max_examples=200)
def test_work_status_matches_legacy(text, codes):
    assert core_work.classify_verdict(text) == legacy_work.classify_verdict(text)
    assert core_work.infer_status(
        user_verdicts=[text], work_event_status_codes=codes) == \
        legacy_work.infer_status(
            user_verdicts=[text], work_event_status_codes=codes)
