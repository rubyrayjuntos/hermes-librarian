"""Property tests for session-diverse candidate selection (hermes_memory.diversify)."""
from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from hermes_memory.diversify import diversify_seeds, session_diverse_order

# Rank-ordered session labels; None = a candidate with no session (doc chunk, memory entry).
sessions_st = st.lists(st.one_of(st.none(), st.integers(min_value=0, max_value=6)), max_size=60)
k_st = st.integers(min_value=0, max_value=30)
cap_st = st.integers(min_value=-1, max_value=31)


@settings(max_examples=400)
@given(sessions_st, k_st, cap_st)
def test_order_is_a_permutation(sessions, k, cap):
    order = session_diverse_order(sessions, k=k, per_session=cap)
    assert sorted(order) == list(range(len(sessions)))


@settings(max_examples=400)
@given(sessions_st, k_st, cap_st)
def test_head_size_is_unchanged(sessions, k, cap):
    """The head is exactly as long as the plain top-k: no candidate slot is ever lost."""
    order = session_diverse_order(sessions, k=k, per_session=cap)
    head = order[:min(k, len(sessions))]
    assert len(head) == min(k, len(sessions))


@settings(max_examples=400)
@given(sessions_st, k_st, cap_st)
def test_head_and_tail_keep_rank_order(sessions, k, cap):
    order = session_diverse_order(sessions, k=k, per_session=cap)
    h = min(k, len(sessions))
    assert order[:h] == sorted(order[:h])
    assert order[h:] == sorted(order[h:])


@settings(max_examples=400)
@given(sessions_st, k_st, cap_st)
def test_rank_one_always_kept(sessions, k, cap):
    order = session_diverse_order(sessions, k=k, per_session=cap)
    if sessions and k > 0:
        assert 0 in order[:k]


@settings(max_examples=400)
@given(sessions_st, k_st)
def test_off_values_are_identity(sessions, k):
    """per_session < 1 or >= k: byte-for-byte today's ranked list."""
    n = len(sessions)
    assert session_diverse_order(sessions, k=k, per_session=0) == list(range(n))
    assert session_diverse_order(sessions, k=k, per_session=max(k, 1)) == list(range(n))


@settings(max_examples=400)
@given(sessions_st, st.integers(min_value=2, max_value=30), st.integers(min_value=1, max_value=29))
def test_cap_holds_whenever_refill_is_not_needed(sessions, k, cap):
    """If enough candidates pass the cap, no session exceeds it in the head."""
    order = session_diverse_order(sessions, k=k, per_session=cap)
    h = min(k, len(sessions))
    counts: dict = {}
    passing = 0
    for s in sessions:
        if s is None or counts.get(s, 0) < cap:
            passing += 1
        if s is not None:
            counts[s] = counts.get(s, 0) + 1
    # number of candidates that could pass the cap at all, over the whole pool
    capped_total = sum(1 for s in sessions if s is None) + sum(min(c, cap) for c in counts.values())
    if capped_total >= h:
        head_counts: dict = {}
        for i in order[:h]:
            s = sessions[i]
            if s is not None:
                head_counts[s] = head_counts.get(s, 0) + 1
        assert all(c <= cap for c in head_counts.values())


@settings(max_examples=400)
@given(sessions_st, st.integers(min_value=1, max_value=30), st.integers(min_value=1, max_value=29))
def test_head_never_has_fewer_sessions_than_plain_top_k(sessions, k, cap):
    """The point of the flag: the head covers at least as many distinct sessions as plain top-k."""
    order = session_diverse_order(sessions, k=k, per_session=cap)

    def distinct(idx):
        return len({sessions[i] for i in idx if sessions[i] is not None})

    assert distinct(order[:k]) >= distinct(range(min(k, len(sessions))))


@settings(max_examples=200)
@given(sessions_st, st.integers(min_value=1, max_value=30), st.integers(min_value=1, max_value=29))
def test_diversify_seeds_matches_order(sessions, k, cap):
    seeds = [{"id": str(i), "session_id": s} for i, s in enumerate(sessions)]
    out = diversify_seeds(seeds, k=k, per_session=cap)
    assert [int(d["id"]) for d in out] == session_diverse_order(sessions, k=k, per_session=cap)


def test_worked_example():
    # Plain top-4 is four turns of session a; per_session 2 brings in b and c.
    sessions = ["a", "a", "a", "a", "b", "c", "a"]
    assert session_diverse_order(sessions, k=4, per_session=2) == [0, 1, 4, 5, 2, 3, 6]
