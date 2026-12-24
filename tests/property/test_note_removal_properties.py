"""Properties of note removal (data-loss regression, 2026-12-23).

Model-based Hypothesis properties: random note sets for two owners and two lists, random
removal requests shaped like Hermes's (previous_content, old_text only, plain content,
blank), applied through the plugin store and the core storage. An independent Python
model states the required behavior:

1. previous_content present: delete only the note whose content equals it;
2. else old_text present: delete only if exactly one note contains it;
3. else non-empty content: delete every note containing it (documented substring rule);
4. empty or whitespace-only text never deletes anything;
5. other owners and the other list are never affected.

Notes are sentences from this repository's own docs. Runs on a real throwaway PostgreSQL.
"""
from __future__ import annotations

import asyncio
import pathlib

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

pytestmark = [pytest.mark.property, pytest.mark.integration]

REPO = pathlib.Path(__file__).resolve().parents[2]


def _doc_notes() -> list[str]:
    notes: list[str] = []
    for name in ("PRINCIPLES.md", "README.md", "CONTRIBUTING.md", "GOVERNANCE.md"):
        for line in (REPO / name).read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if (30 <= len(s) <= 160 and not s.startswith(("#", "|", "-", "<", chr(96), "*"))
                    and s not in notes and "http" not in s):
                notes.append(s)
    return notes


NOTES = _doc_notes()
BLANK = st.sampled_from(["", " ", "   ", "\t", "\n", " \n "])
OWNERS = ("prop-owner-a", "prop-owner-b")
TARGETS = ("memory", "user")


def _fragment(note: str) -> str:
    words = note.split()
    return " ".join(words[: max(1, min(3, len(words)))])


FRAGMENTS = sorted({_fragment(n) for n in NOTES} | {w for n in NOTES for w in n.split()[:4]})

request_st = st.one_of(
    st.tuples(st.just("previous"), st.sampled_from(NOTES)),
    st.tuples(st.just("previous"), BLANK),
    st.tuples(st.just("previous_missing"), st.sampled_from(FRAGMENTS)),
    st.tuples(st.just("old"), st.sampled_from(FRAGMENTS + NOTES)),
    st.tuples(st.just("old"), BLANK),
    st.tuples(st.just("content"), st.sampled_from(FRAGMENTS + NOTES)),
    st.tuples(st.just("content"), BLANK),
)


def _blank(s) -> bool:
    return not isinstance(s, str) or not s.strip()


def build_request(kind: str, text: str) -> tuple[str, dict]:
    if kind == "previous":
        return "", {"old_text": text[:10] if isinstance(text, str) else "", "previous_content": text}
    if kind == "previous_missing":
        # previous_content names a note that is not stored verbatim
        return "", {"old_text": text, "previous_content": text + " (not stored)"}
    if kind == "old":
        return "", {"old_text": text}
    return text, {}


def model(rows: list[str], content: str, meta: dict) -> list[str]:
    """Expected remaining notes for one owner+list."""
    if "previous_content" in meta and not _blank(meta["previous_content"]):
        prev = meta["previous_content"]
        return [r for r in rows if r != prev]
    if "old_text" in meta:
        old = meta["old_text"]
        if _blank(old):
            return list(rows)
        hits = [r for r in rows if old in r]
        return [r for r in rows if r not in hits] if len(hits) == 1 else list(rows)
    if "previous_content" in meta:  # blank previous_content and no old_text
        return list(rows)
    if _blank(content):
        return list(rows)
    return [r for r in rows if content not in r]


_LOOP = asyncio.new_event_loop()
_STATE: dict = {}


def _run(coro):
    return _LOOP.run_until_complete(coro)


@pytest.fixture(scope="module")
def pg(request):
    import os
    dsn = request.getfixturevalue("migrated_db")
    assert "hermes_test" in dsn
    for bad in (":5450/", ":5452/", ":5453/", ":5461/"):
        assert bad not in dsn
    import asyncpg

    from castellan.storage import _StorageContext
    from hermes_librarian.store import Store

    async def setup():
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=2)
        return pool

    pool = _run(setup())
    _STATE["pool"] = pool
    _STATE["plugin"] = Store(pool, graph_name="hermes_knowledge")
    _STATE["core"] = _StorageContext(pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    yield _STATE
    _run(pool.close())
    os.environ.pop("_", None)


async def _load(pool, rows_by_key):
    await pool.execute("TRUNCATE memory_entries RESTART IDENTITY CASCADE")
    for (owner, target), rows in rows_by_key.items():
        for r in rows:
            await pool.execute(
                "INSERT INTO memory_entries(agent_identity, target, content) VALUES ($1,$2,$3)",
                owner, target, r)


async def _dump(pool):
    rows = await pool.fetch("SELECT agent_identity, target, content FROM memory_entries")
    out: dict = {}
    for r in rows:
        out.setdefault((r["agent_identity"], r["target"]), []).append(r["content"])
    return out


layout_st = st.fixed_dictionaries({
    (o, t): st.lists(st.sampled_from(NOTES), max_size=6, unique=True)
    for o in OWNERS for t in TARGETS
})


@pytest.mark.parametrize("side", ["plugin", "core"])
@settings(max_examples=200, deadline=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(layout=layout_st, owner=st.sampled_from(OWNERS), target=st.sampled_from(TARGETS),
       req=request_st)
def test_removal_matches_the_model_and_touches_nothing_else(pg, side, layout, owner, target, req):
    pool = pg["pool"]
    store = pg[side]
    kind, text = req
    content, meta = build_request(kind, text)
    _run(_load(pool, layout))
    if hasattr(store, "remove_memory_from_write"):
        _run(store.remove_memory_from_write(owner, target, content, meta))
    else:  # code before the fix: the write path passed only content
        _run(store.remove_memory_entries(owner, target, content))
    after = _run(_dump(pool))
    expected_here = sorted(model(layout[(owner, target)], content, meta))
    assert sorted(after.get((owner, target), [])) == expected_here, (
        f"{side}/{kind}: had {len(layout[(owner, target)])}, left "
        f"{len(after.get((owner, target), []))}, expected {len(expected_here)}")
    for key, rows in layout.items():
        if key != (owner, target):
            assert sorted(after.get(key, [])) == sorted(rows), f"{side}: another owner/list changed"


@pytest.mark.parametrize("side", ["plugin", "core"])
@settings(max_examples=200, deadline=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(rows=st.lists(st.sampled_from(NOTES), min_size=1, max_size=6, unique=True),
       blank=BLANK, target=st.sampled_from(TARGETS))
def test_store_remove_with_blank_text_deletes_nothing(pg, side, rows, blank, target):
    pool = pg["pool"]
    owner = OWNERS[0]
    _run(_load(pool, {(owner, target): rows}))
    removed = _run(pg[side].remove_memory_entries(owner, target, blank))
    after = _run(_dump(pool))
    assert removed == 0
    assert sorted(after.get((owner, target), [])) == sorted(rows)
