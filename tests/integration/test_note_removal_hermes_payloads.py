"""Removing one note deletes only that note (data-loss regression, 2026-12-23).

Hermes tells a memory provider about a removed note with
on_memory_write('remove', target, content='', metadata={'old_text': ..., 'previous_content': ...}).
The plugin and the core used only content, so the delete became LIKE '%%' and removed
every note of that owner and list.

Payloads come from Hermes's real MemoryManager.notify_memory_tool_write (see
tests/helpers/hermes_memory_payloads.py), driven through the real provider callback
HermesLibrarianMemoryProvider.on_memory_write and the core's public mutate_memory,
on a real throwaway PostgreSQL. Notes are sentences from this repository's own docs.
Embeddings come from real nomic-embed-text through local Ollama when it answers.
Failure messages report counts only, never note text.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import subprocess
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

pytestmark = [pytest.mark.integration]

REPO = pathlib.Path(__file__).resolve().parents[2]
HELPER = REPO / "tests" / "helpers" / "hermes_memory_payloads.py"
HERMES_PY = pathlib.Path("/home/rswan/.hermes/hermes-agent/venv/bin/python")
OLLAMA = "http://127.0.0.1:11434/v1"


def doc_notes(limit: int = 12) -> list[str]:
    notes: list[str] = []
    for name in ("PRINCIPLES.md", "README.md", "CONTRIBUTING.md", "GOVERNANCE.md"):
        for line in (REPO / name).read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if (40 <= len(s) <= 160 and not s.startswith(("#", "|", "-", "<", chr(96), "*"))
                    and s not in notes and "http" not in s):
                notes.append(s)
            if len(notes) >= limit:
                return notes
    return notes


def hermes_payloads(notes: list[tuple[str, str]], ops: list[dict]) -> list[dict]:
    if not HERMES_PY.exists():
        pytest.skip("Hermes interpreter not installed; real payloads unavailable")
    proc = subprocess.run(
        [str(HERMES_PY), str(HELPER)], input=json.dumps({"notes": notes, "ops": ops}),
        capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, "hermes payload helper failed"
    return json.loads(proc.stdout)


def ollama_up() -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as r:
            return any(m["name"].startswith("nomic-embed-text") for m in json.load(r)["models"])
    except Exception:
        return False


@pytest.fixture
def guarded_dsn(request, hermes_test_dsn):
    import psycopg
    parts = urlsplit(hermes_test_dsn)
    port = parts.port or 5432
    if not (parts.hostname in ("127.0.0.1", "localhost") and port not in (5450, 5452, 5453, 5461)
            and "hermes_test" in parts.path):
        pytest.fail("refusing non-disposable database target", pytrace=False)
    with psycopg.connect(host=parts.hostname, port=port, dbname="postgres",
                         user=unquote(parts.username), password=unquote(parts.password),
                         connect_timeout=5) as conn:
        names = [n for (n,) in conn.execute("SELECT datname FROM pg_database").fetchall()]
    assert not any(n.startswith("hermes_memory") for n in names)
    request.getfixturevalue("migrated_db")
    return hermes_test_dsn


async def snapshot(dsn: str) -> dict[tuple[str, str], list[str]]:
    import asyncpg
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT agent_identity, target, content FROM memory_entries ORDER BY id")
    finally:
        await conn.close()
    out: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        out.setdefault((r["agent_identity"], r["target"]), []).append(r["content"])
    return out


def counts(snap) -> dict[str, int]:
    return {f"{o}/{t}": len(v) for (o, t), v in sorted(snap.items())}


class _Recorder:
    def __init__(self, out, inner):
        self.out, self.inner = out, inner

    def emit(self, *a, **k):
        self.out.append((a, k))
        if self.inner is not None:
            return self.inner.emit(*a, **k)

    def __getattr__(self, name):
        return getattr(self.inner, name)


class PluginDriver:
    """The real provider, initialized normally; writes go through on_memory_write."""

    def __init__(self, dsn: str, owner: str):
        from hermes_librarian.config import HermesLibrarianConfig
        from hermes_librarian.provider import HermesLibrarianMemoryProvider
        kw = {"embed_url": OLLAMA} if ollama_up() else {}
        cfg = HermesLibrarianConfig(dsn=dsn, work_capture=False, extract_mode="rules_only", **kw)
        self.p = HermesLibrarianMemoryProvider(config=cfg)
        self.p.initialize(session_id=f"nr-{owner}", agent_identity=owner)
        assert self.p._initialized, "provider did not initialize"
        self.owner = owner
        self.decisions: list = []
        self.p._decisions = _Recorder(self.decisions, getattr(self.p, "_decisions", None))

    def send(self, call: dict) -> None:
        self.p.on_memory_write(call["action"], call["target"], call["content"],
                               dict(call["metadata"]))
        self.drain()

    def send_raw_item(self, item: dict) -> None:
        """Replay path: an outbox row written before the upgrade, re-queued as stored."""
        self.p._write_queue.put_nowait(dict(item))
        self.drain()

    def drain(self) -> None:
        asyncio.run_coroutine_threadsafe(
            self.p._write_queue.join(), self.p._loop).result(timeout=120)

    def close(self) -> None:
        self.p.shutdown()


class CoreDriver:
    """The core's public mutate_memory on an opened handle for one owner."""

    def __init__(self, dsn: str, owner: str):
        from castellan import AuthorityPolicy, CastellanConfig, open_castellan
        parts = urlsplit(dsn)
        kw = {"embed_url": OLLAMA} if ollama_up() else {}
        self.config = CastellanConfig.from_environment(
            {"CASTELLAN_PG_PASSWORD": unquote(parts.password)},
            host=parts.hostname, port=parts.port or 5432, user=unquote(parts.username),
            database=parts.path.lstrip("/"), application_name=f"note-removal-{uuid4().hex[:8]}",
            open_timeout_s=15, close_timeout_s=10, **kw)
        self.policy = AuthorityPolicy()
        self.caller = self.policy.issue_subject("note-removal-test")
        self.policy.grant(self.caller, owner=owner, scope="memory",
                          actions=("open", "mutate_memory"))
        self.owner = owner
        self._open = open_castellan

    async def send_many(self, calls: list[dict]) -> None:
        from castellan import mutate_memory
        async with self._open(config=self.config, policy=self.policy, caller=self.caller,
                              version="0.1", principal="python", owner=self.owner,
                              scope="memory") as handle:
            for call in calls:
                res = await mutate_memory(
                    handle, self.caller, action=call["action"], target=call["target"],
                    content=call["content"], metadata=dict(call["metadata"]))
                assert res.status == "admitted", res.status
            engine = handle._get_write_engine()
            await asyncio.wait_for(engine._write_queue.join(), timeout=120)


async def seed_plugin(dsn, owner, layout):
    d = PluginDriver(dsn, owner)
    try:
        for target, notes in layout.items():
            for n in notes:
                d.send({"action": "add", "target": target, "content": n, "metadata": {}})
    finally:
        d.close()


async def seed_core(dsn, owner, layout):
    calls = [{"action": "add", "target": t, "content": n, "metadata": {}}
             for t, notes in layout.items() for n in notes]
    await CoreDriver(dsn, owner).send_many(calls)


async def seed(side, dsn, owner, layout):
    await (seed_plugin if side == "plugin" else seed_core)(dsn, owner, layout)


async def deliver(side, dsn, owner, calls):
    if side == "plugin":
        d = PluginDriver(dsn, owner)
        try:
            for c in calls:
                d.send(c)
        finally:
            d.close()
    else:
        await CoreDriver(dsn, owner).send_many(calls)


async def truncate(dsn):
    import asyncpg
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute("TRUNCATE memory_entries, durable_job RESTART IDENTITY CASCADE")
    finally:
        await conn.close()


NOTES = doc_notes()


def removal_call_for(target: str, note: str, old_text: str, notes: list[str]) -> dict:
    res = hermes_payloads([(target, n) for n in notes],
                          [{"action": "remove", "target": target, "old_text": old_text}])
    assert res[0]["ok"] and len(res[0]["calls"]) == 1
    call = res[0]["calls"][0]
    assert call["action"] == "remove" and call["content"] == ""
    assert call["metadata"].get("previous_content") == note
    return call


@pytest.mark.parametrize("side", ["plugin", "core"])
async def test_hermes_remove_deletes_only_the_named_note(guarded_dsn, side):
    dsn = guarded_dsn
    await truncate(dsn)
    owner, other = f"nr-a-{uuid4().hex[:6]}", f"nr-b-{uuid4().hex[:6]}"
    mem, usr = NOTES[:5], NOTES[5:7]
    victim = mem[2]
    call = removal_call_for("memory", victim, victim[:30], mem)
    layout = {"memory": mem, "user": usr}
    await seed(side, dsn, owner, layout)
    await seed(side, dsn, other, {"memory": mem[:3]})
    before = await snapshot(dsn)
    assert len(before[(owner, "memory")]) == 5, counts(before)
    await deliver(side, dsn, owner, [call])
    after = await snapshot(dsn)
    assert sorted(after.get((owner, "memory"), [])) == sorted(n for n in mem if n != victim), (
        f"{side}: before {counts(before)} after {counts(after)}")
    assert sorted(after.get((owner, "user"), [])) == sorted(usr), counts(after)
    assert sorted(after.get((other, "memory"), [])) == sorted(mem[:3]), counts(after)


@pytest.mark.parametrize("side", ["plugin", "core"])
async def test_remove_with_only_old_text_needs_exactly_one_match(guarded_dsn, side):
    dsn = guarded_dsn
    await truncate(dsn)
    owner = f"nr-o-{uuid4().hex[:6]}"
    base = NOTES[0]
    shared = " ".join(base.split()[:2])
    a, b, c = base, base + " " + NOTES[1], NOTES[3]
    assert shared in a and shared in b and shared not in c
    await seed(side, dsn, owner, {"memory": [a, b, c]})
    ambiguous = {"action": "remove", "target": "memory", "content": "",
                 "metadata": {"old_text": shared}}
    missing = {"action": "remove", "target": "memory", "content": "",
               "metadata": {"old_text": "zzqx-no-such-phrase"}}
    unique = {"action": "remove", "target": "memory", "content": "",
              "metadata": {"old_text": c[:25]}}
    for call in (ambiguous, missing):
        await deliver(side, dsn, owner, [call])
        snap = await snapshot(dsn)
        assert sorted(snap.get((owner, "memory"), [])) == sorted([a, b, c]), counts(snap)
    await deliver(side, dsn, owner, [unique])
    snap = await snapshot(dsn)
    assert sorted(snap.get((owner, "memory"), [])) == sorted([a, b]), counts(snap)


@pytest.mark.parametrize("side", ["plugin", "core"])
async def test_blank_remove_and_replayed_blank_outbox_item_delete_nothing(guarded_dsn, side):
    dsn = guarded_dsn
    await truncate(dsn)
    owner = f"nr-e-{uuid4().hex[:6]}"
    mem = NOTES[:4]
    await seed(side, dsn, owner, {"memory": mem})
    blanks = [
        {"action": "remove", "target": "memory", "content": "", "metadata": {}},
        {"action": "remove", "target": "memory", "content": "   ", "metadata": {}},
        {"action": "remove", "target": "memory", "content": "",
         "metadata": {"old_text": "  ", "previous_content": ""}},
    ]
    for call in blanks:
        await deliver(side, dsn, owner, [call])
        if side == "plugin":
            d = PluginDriver(dsn, owner)
            try:
                d.send_raw_item({"type": "memory", "agent_identity": owner, "action": "remove",
                                 "target": "memory", "content": call["content"],
                                 "metadata": dict(call["metadata"]), "_replayed": True,
                                 "op_id": uuid4().hex})
            finally:
                d.close()
        snap = await snapshot(dsn)
        assert sorted(snap.get((owner, "memory"), [])) == sorted(mem), counts(snap)


async def test_store_remove_refuses_blank_text_in_both_stores(guarded_dsn, store):
    from castellan.storage import _StorageContext
    owner = f"nr-s-{uuid4().hex[:6]}"
    mem = NOTES[:3]
    for n in mem:
        await store.upsert_memory_entry(owner, "memory", n, None)
    core_store = _StorageContext(store.pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    for s in (store, core_store):
        for blank in ("", "   ", "\n\t"):
            assert await s.remove_memory_entries(owner, "memory", blank) == 0
    snap = await snapshot(guarded_dsn)
    assert sorted(snap[(owner, "memory")]) == sorted(mem)


async def test_non_empty_content_without_metadata_keeps_substring_behavior(guarded_dsn, store):
    from castellan.storage import _StorageContext
    owner = f"nr-c-{uuid4().hex[:6]}"
    core_store = _StorageContext(store.pool, "hermes_knowledge", "nomic-embed-text", 768, 100)
    for s, target in ((store, "memory"), (core_store, "user")):
        for n in NOTES[:3]:
            await s.upsert_memory_entry(owner, target, n, None)
        word = NOTES[0].split()[0]
        hits = sum(1 for n in NOTES[:3] if word in n)
        assert await s.remove_memory_entries(owner, target, word) == hits
        snap = await snapshot(guarded_dsn)
        assert sorted(snap.get((owner, target), [])) == sorted(
            n for n in NOTES[:3] if word not in n)


@pytest.mark.parametrize("side", ["plugin", "core"])
@pytest.mark.parametrize("kind", ["patch_span", "patch_whole", "store_replace"])
async def test_hermes_patch_and_replace_correct_exactly_one_note(guarded_dsn, side, kind):
    dsn = guarded_dsn
    await truncate(dsn)
    owner = f"nr-r-{uuid4().hex[:6]}"
    mem = NOTES[:5]
    target_note = mem[1]
    span = " ".join(target_note.split()[:3])
    if kind == "patch_span":
        op = {"action": "patch", "target": "memory", "old_text": span, "content": span + " revised"}
        new_note = target_note.replace(span, span + " revised", 1)
    elif kind == "patch_whole":
        op = {"action": "patch", "target": "memory", "old_text": target_note, "content": NOTES[6]}
        new_note = NOTES[6]
    else:
        op = {"via": "store_replace", "target": "memory", "old_text": span, "content": NOTES[7]}
        new_note = NOTES[7]
    res = hermes_payloads([("memory", n) for n in mem], [op])
    assert res[0]["ok"], "hermes edit did not commit"
    call = res[0]["calls"][0]
    assert call["action"] == "replace"
    assert call["metadata"].get("previous_content") == target_note
    assert call["content"] == new_note
    await seed(side, dsn, owner, {"memory": mem})
    await deliver(side, dsn, owner, [call])
    snap = await snapshot(dsn)
    got = sorted(snap.get((owner, "memory"), []))
    want = sorted([n for n in mem if n != target_note] + [new_note])
    assert got == want, (
        f"{side}/{kind}: notes after {len(got)}, expected {len(want)}, "
        f"old note still present {target_note in got}, new note present {new_note in got}")
