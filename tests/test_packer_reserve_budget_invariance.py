"""Sprint 9 Phase A: which hits take the full-span slots must not depend on budget the block
does not use. The Sprint 8b cap sweep lost turns at caps 2000/4000 (32 and 29 questions): the
reserve slice (30% of the budget, global rank order) grew with the budget, filled all
full_span_cap slots by rank, and the grounded-first bucket pass never ran -- so user turns that
won a slot at 1080 became pointers at bigger caps
(docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json, phase_a).
"""
import re

from hermes_librarian.provider_helpers import _pack_span_injection

FULL = re.compile(r'<span id="(\d+)"(?![^>]*neighbor="true")')


def _items():
    out = []
    for i in range(1, 9):
        role = "assistant" if i <= 4 else "user"
        out.append({"turn_id": i, "id": str(i), "src": "conversation", "score": 0.9 - i * 0.01,
                    "role": role, "speaker": role, "content": f"turn {i} " + "word " * 120,
                    "created_at": "2026-09-02T16:35:00+00:00", "session_id": f"s{i}"})
    return out


def _full(block):
    return set(FULL.findall(block))


def test_full_span_choice_is_the_same_at_the_served_cap_and_a_raised_budget():
    a = _pack_span_injection(_items(), token_budget=1080, full_span_cap=4, pointer_cap=15, pointer_token_budget=300)
    b = _pack_span_injection(_items(), token_budget=4000, full_span_cap=4, pointer_cap=15, pointer_token_budget=300)
    assert len(_full(a)) == 4
    assert _full(a) == _full(b)
