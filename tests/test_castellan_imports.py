"""Castellan must open and close without any Hermes host, MCP SDK, or model/LLM dependency.

Blocked modules are refused by a meta-path finder that also RECORDS every attempt,
so a fallback that swallows ImportError still fails the test.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC_CASTELLAN = REPO / "src" / "castellan"

BLOCKED = (
    "agent",
    "hermes_agent",
    "mcp",
    "fastembed",
    "openai",
    "tiktoken",
    "hermes_librarian",
    "hermes_memory",
)

PROBE = r"""
import asyncio, json, sys
sys.path.insert(0, %r)
BLOCKED = %r
attempts = []
class Blocker:
    def find_spec(self, name, path=None, target=None):
        if any(name == b or name.startswith(b + ".") for b in BLOCKED):
            attempts.append(name)
            raise ImportError("blocked for castellan isolation test: " + name)
        return None
sys.meta_path.insert(0, Blocker())
from castellan import AuthorityPolicy, CastellanConfig, open_castellan
from castellan.errors import StorageUnavailable
import castellan.embedding  # must not load model/HTTP dependencies at import time
import castellan._adaptive  # CAP-030 pure deps: no host/model dependency
import castellan._fusion  # CAP-027 RRF: no host/model dependency
import castellan._lexical  # CAP-027 lexical/recency: no host/model dependency
import castellan.storage  # extracted lexical_search SQL boundary
import castellan._claim_walk  # CAP-028 claim walk: no host/model dependency
import castellan._entities  # CAP-028 normalization: no host/model dependency
import castellan._retrieve_hybrid  # CAP-028/029 orchestration: no host/model dependency
import castellan._quantities  # CAP-031 quantity routing: no host/model dependency
import castellan._age_cypher  # CAP-025 cypher helpers: no host/model dependency
import castellan._store_merge  # CAP-025 batched MERGE: no host/model dependency
import castellan._ingest_docs  # CAP-025 document indexing: no host/model dependency
import castellan._prefetch  # CAP-032 prefetch assembly: no host/model dependency
import castellan._ingest  # PR 3 ingestion engine: no host/model dependency
import castellan._turn_filter  # PR 3 admission filter: pure
import castellan._write_outcome  # PR 3 ledger: pure
import castellan._reception  # PR 3 reception stage: pure
import castellan._extract_nouns  # PR 3 noun stage: pure
import castellan._claim_store  # PR 3 claim-record store functions
import castellan._extraction  # PR 4a extraction engine: no host/model dependency
import castellan._extract_publish  # PR 4a publish: no host/model dependency
import castellan._model_extract  # PR 4a model client shape/grounding: client host-side
import castellan._work_status  # PR 4a work status: pure
import castellan._work_artifact_verify  # PR 4a artifact verify: local subprocess only
import castellan._hmac_keys  # PR 4a HMAC key reader: env mapping only
import castellan._turn_boundaries  # PR 4a segment boundaries: pure
import castellan._decision_log  # PR 5 decision capture: no host/model dependency
import castellan._metrics  # PR 5 stewardship metrics: pure
import castellan._shadow  # PR 5 shadow recording: hashed keys only
import castellan._stewardship  # PR 5 settings: pure
import castellan._compaction  # PR 5 compaction: pure keepers + store calls
import castellan._verify  # PR 5 verify core: no CLI/host dependency
import castellan._walk  # PR 6 walk scoring: pure
import castellan._expand  # PR 6 graph expansion: store calls only
import castellan._tools  # PR 6 tool semantics: core prefetch/rendering only
import castellan._explorer  # PR 6 explorer store queries
import castellan._graph_view  # PR 6 graph data helpers: pure
import castellan._graph_data  # PR 6 graph inspection data queries
import castellan._modules  # PR 6 module manifest/doctor core
policy = AuthorityPolicy()
caller = policy.issue_subject("probe-app")
policy.grant(caller, owner="owner-a", scope="notes", actions=frozenset({"open"}))
cfg = CastellanConfig.from_environment(
    {"CASTELLAN_PG_PASSWORD": "probe-password-0123456789"},
    port=1, database="hermes_test", open_timeout_s=3,
)
async def main():
    try:
        async with open_castellan(config=cfg, policy=policy, caller=caller, version="0.1",
                                  principal="probe", owner="owner-a", scope="notes"):
            pass
        outcome = "opened"
    except StorageUnavailable:
        outcome = "storage_unavailable"
    print(json.dumps({"attempts": attempts, "outcome": outcome}))
asyncio.run(main())
""" % (str(REPO / "src"), BLOCKED)


def test_open_path_imports_no_host_or_model_dependency(tmp_path) -> None:
    env = {"PATH": "/usr/bin:/bin"}
    proc = subprocess.run(
        [sys.executable, "-I", "-c", PROBE],
        cwd=tmp_path,  # outside the checkout
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["attempts"] == []
    assert result["outcome"] == "storage_unavailable"


def test_castellan_sources_have_no_reverse_dependencies() -> None:
    forbidden = re.compile(
        r"^\s*(?:from|import)\s+(agent|hermes_agent|mcp|fastembed|openai|tiktoken|"
        r"hermes_librarian|hermes_memory)\b",
        re.M,
    )
    offenders = []
    for path in SRC_CASTELLAN.rglob("*.py"):
        for m in forbidden.finditer(path.read_text(encoding="utf-8")):
            # The existing tokenizer is loaded only when its private module is used.
            if path.name == "_tokens.py" and m.group(0).strip() == "import tiktoken":
                tree = ast.parse(path.read_text(encoding="utf-8"))
                line = path.read_text(encoding="utf-8").count("\n", 0, m.end()) + 1
                if any(
                    isinstance(node, ast.FunctionDef) and node.name == "_load_encoding"
                    and any(isinstance(child, ast.Import) and child.lineno == line
                            for child in ast.walk(node))
                    for node in tree.body
                ):
                    continue
            # Private embedding engine may import its existing dependencies only
            # lazily inside the two functions that actually construct a backend.
            if path.name == "embedding.py" and m.group(0).strip() in ("from fastembed", "from openai"):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.FunctionDef) and node.name == {"from fastembed": "_ensure_fastembed", "from openai": "__init__"}[m.group(0).strip()]:
                        if any(
                            isinstance(child, ast.ImportFrom)
                            and child.module == m.group(0).strip().split()[1]
                            and child.lineno == path.read_text(encoding="utf-8").count("\n", 0, m.end()) + 1
                            for child in ast.walk(node)
                        ):
                            break
                else:
                    offenders.append(f"{path.relative_to(REPO)}: {m.group(0).strip()}")
                continue
            offenders.append(f"{path.relative_to(REPO)}: {m.group(0).strip()}")
    assert offenders == []
