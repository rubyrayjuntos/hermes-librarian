"""Hermes payload source for the note-removal tests.

Runs under Hermes's own interpreter (the repo venv does not ship Hermes). It drives
Hermes's real built-in memory tool (tools.memory_tool) against a throwaway memory
directory and hands each committed result to the real
MemoryManager.notify_memory_tool_write, recording exactly what a provider's
on_memory_write receives. Input: JSON {"notes": [...], "ops": [...]} on stdin.
Output: JSON list of recorded calls on stdout. Nothing is written outside a temp dir.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

HERMES = "/home/rswan/.hermes/hermes-agent"
sys.path.insert(0, HERMES)

import tools.memory_tool as mt  # noqa: E402
from agent.memory_manager import MemoryManager  # noqa: E402
from agent.memory_provider import MemoryProvider  # noqa: E402
from tools.memory_tool import MemoryStore, memory_tool  # noqa: E402


class _Recorder(MemoryProvider):
    def __init__(self) -> None:
        self.calls: list[dict] = []

    @property
    def name(self) -> str:
        return "recording"

    def is_available(self) -> bool:
        return True

    def initialize(self, session_id: str, **kwargs) -> None:
        pass

    def get_tool_schemas(self):
        return []

    def shutdown(self) -> None:
        pass

    def on_memory_write(self, action, target, content, metadata=None):
        self.calls.append({"action": action, "target": target, "content": content,
                           "metadata": dict(metadata or {})})


def main() -> None:
    spec = json.load(sys.stdin)
    tmp = tempfile.mkdtemp(prefix="hermes-note-removal-")
    mt.get_memory_dir = lambda: pathlib.Path(tmp)
    store = MemoryStore()
    store.load_from_disk()
    manager = MemoryManager()
    recorder = _Recorder()
    manager.add_provider(recorder)
    out = []
    for target, note in spec["notes"]:
        args = {"action": "add", "target": target, "content": note}
        result = memory_tool(store=store, **args)
        manager.notify_memory_tool_write(result, args)
    for op in spec["ops"]:
        before = len(recorder.calls)
        if op.get("via") == "store_replace":
            # 'replace' is no longer offered to the model but the store still applies it
            # for writes staged before its removal; mirror that committed result.
            res = store.replace(op.get("target", "memory"), op["old_text"], op["content"])
            result = json.dumps(res) if not isinstance(res, str) else res
            args = {"action": "replace", "target": op.get("target", "memory"),
                    "old_text": op["old_text"], "content": op["content"]}
        else:
            args = {k: v for k, v in op.items() if k != "via"}
            result = memory_tool(store=store, **args)
        ok = json.loads(result).get("success") is True
        manager.notify_memory_tool_write(
            result, args, build_metadata=lambda: {"session_id": "hermes-test-session"})
        out.append({"ok": ok, "calls": recorder.calls[before:]})
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    main()

