"""Sprint 9: free packer vs flower ablation inside the served 1080-token cap (no model calls).

Every phase is the served recall-first default (vector_k 12, no similarity floor in vector mode,
tiered on, full_span_cap 4, pointer_cap 15, pointer_token_budget 300, cap 1080) plus at most the
Sprint 9 flags, all of which default off:

  base              nothing changed
  flower_next_k2    neighbor_source flower, neighbor_radius 2: seed turns, then 1-2 NEXT hops on the
                    Session/Turn flower (read-only SQL over the AGE label tables), neighbours packed
                    by query similarity instead of prev/next
  sql_next_k2       neighbor_source sql, neighbor_radius 2: the same window from conversations (control)
  pointer_promote   a pointer-only session's best turn displaces the lowest-scoring full span
  match_window      a full span renders the 600 characters around the best query match, not the head
  combo_*           combinations of single-arm winners (see COMBOS)

'cypher-probe' times Cypher MATCH hops on a few seed turns (statement_timeout bounded) so the flower
arm's choice of label-table SQL is measured, not assumed. 'summarize' writes one aggregate JSON
(ids, hashes, numbers only).

  python3 lme_sprint9_exit.py run --phase base
  python3 lme_sprint9_exit.py cypher-probe --seeds 10
  python3 lme_sprint9_exit.py summarize --out ../artifacts/committed/<file>.json \
      --failure-analysis <json> --reader-triage <json> --reference-trace <capsweep_cap_1080.jsonl>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from pathlib import Path

import lme_adaptive_exit as ax
import lme_paths

SINGLE = ("base", "flower_next_k2", "sql_next_k2", "pointer_promote", "match_window")
ARM_FLAGS: dict[str, dict] = {
    "base": {},
    "flower_next_k2": {"neighbor_source": "flower", "neighbor_radius": 2},
    "sql_next_k2": {"neighbor_source": "sql", "neighbor_radius": 2},
    "pointer_promote": {"pointer_promote": True},
    "match_window": {"span_window": "match"},
}
# Chosen after the single arms (flower and SQL windows were byte-identical, so the combos use the
# cheaper SQL window): the session-coverage lever with the window lever, then with promotion too.
COMBOS: dict[str, tuple[str, ...]] = {
    "combo_sqlk2_window": ("sql_next_k2", "match_window"),
    "combo_sqlk2_promote_window": ("sql_next_k2", "pointer_promote", "match_window"),
}
SPAN_TAG_RE = re.compile(r"<span\b([^>]*)>")
SPAN_ID_ATTR_RE = re.compile(r'\bid="(\d+)"')
WINDOW = 600


def phases() -> tuple[str, ...]:
    return SINGLE + tuple(COMBOS)


def arm_flags(phase: str) -> dict:
    if phase in ARM_FLAGS:
        return dict(ARM_FLAGS[phase])
    if phase in COMBOS:
        out: dict = {}
        for arm in COMBOS[phase]:
            out.update(ARM_FLAGS[arm])
        return out
    raise ValueError(phase)


def phase_config(phase: str) -> dict:
    cfg = {
        "retrieval_mode": "vector", "question_routing": False, "hybrid_excerpts": False,
        "lexical_arm": False, "recency_rrf": False, "quantity_aggregate": False,
        "adaptive_k": False, "adaptive_k_max": 48, "adaptive_k_rule": "gap",
        "vector_k": 12, "min_similarity": 0.58, "max_tokens": 1200,
        "neighbor_radius": 1, "neighbor_source": "sql", "pointer_promote": False, "span_window": "head",
    }
    cfg.update(arm_flags(phase))
    return cfg


def trace_path(phase: str) -> Path:
    return lme_paths.TRACE_DIR / f"sprint9_{phase}.jsonl"


def split_spans(block: str) -> tuple[list[int], list[int]]:
    """(full span ids, neighbour span ids) in render order."""
    full, neigh = [], []
    for m in SPAN_TAG_RE.finditer(block or ""):
        attrs = m.group(1)
        sid = SPAN_ID_ATTR_RE.search(attrs)
        if sid is None:
            continue
        (neigh if 'neighbor="true"' in attrs else full).append(int(sid.group(1)))
    return full, neigh


def answer_in(answer, text: str) -> bool:
    """The reader-triage rule: exact case-insensitive match, else at least half the answer tokens."""
    import lme_reader_triage as rt

    ans = str(answer or "").strip()
    if ans and ans.lower() in (text or "").lower():
        return True
    return rt._coverage(rt._tokens(ans), text or "") >= 0.5


def rendered_window(content: str, query: str, match: bool) -> str:
    from hermes_librarian.provider_helpers import match_window

    body = (content or "").strip()
    return match_window(body, query, WINDOW)[1] if match else body[:WINDOW]


def gold_window_flags(q: dict, full_prefixes: set, match: bool) -> dict:
    """For gold has_answer turns rendered as full spans: is the answer inside the rendered window?"""
    n_full = n_in = 0
    for sess in q["haystack_sessions"]:
        for t in sess:
            if not t.get("has_answer"):
                continue
            content = t.get("content") or ""
            if content[:120] not in full_prefixes:
                continue
            n_full += 1
            n_in += int(answer_in(q.get("answer"), rendered_window(content, q["question"], match)))
    return {"gold_full_span_turns": n_full, "gold_answer_in_rendered_window": n_in}


def run(phase: str, limit: int | None, *, flags: dict | None = None, path: Path | None = None) -> None:
    """Trace one phase. flags/path default to this sprint's phase_config and trace_path; another
    exit script (lme_span_width_exit.py) passes its own so the trace rows stay comparable."""
    from scripts.eval_answer_only import apply_baseline

    from hermes_librarian.config import load_config
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.tokens import count_tokens, injection_token_cap

    flags = phase_config(phase) if flags is None else dict(flags)
    dataset = json.load(open(lme_paths.dataset_path()))
    ckpt = json.load(open(lme_paths.CHECKPOINT_PATH))
    owner_map, done_ingest = ckpt["owner_map"], set(ckpt["done"])
    path = trace_path(phase) if path is None else Path(path)
    done = ax._load_jsonl(path)
    todo = [q for q in dataset if q["question_id"] in done_ingest and q["question_id"] not in done]
    if limit is not None:
        todo = todo[:limit]
    cfg = load_config()
    apply_baseline(cfg)
    cfg.tiered_injection = True
    for key, value in flags.items():
        setattr(cfg, key, value)
    provider = HermesLibrarianMemoryProvider(config=cfg)
    print(f"{phase}: {len(done)} done, {len(todo)} to run", flush=True)
    for q in todo:
        qid = q["question_id"]
        owner = owner_map[qid]
        for _attempt in range(12):
            provider.initialize(session_id=f"{owner}:gen", agent_identity=owner)
            if getattr(provider, "pool", None) is not None and getattr(provider, "store", None) is not None:
                break
            time.sleep(10)
        else:
            raise SystemExit(f"{phase}: provider init incomplete after retries; no row written")
        provider.config.tiered_injection = True
        for key, value in flags.items():
            setattr(provider.config, key, value)
        timeouts0 = getattr(provider, "prefetch_timeouts", 0)
        t0 = time.monotonic()
        injected = provider.prefetch(q["question"], session_id=f"{owner}:gen:q") or ""
        latency = time.monotonic() - t0
        turn_ids = [int(m) for m in ax.SPAN_ID_RE.findall(injected)]
        pointer_ids = [int(m) for m in ax.POINTER_ID_RE.findall(injected)]
        full_ids, neighbor_ids = split_spans(injected)
        rows_by_id: dict = {}
        foreign = 0
        ids = sorted(set(turn_ids) | set(pointer_ids))
        if ids:
            async def _fetch():
                async with provider.pool.acquire() as conn:
                    return await conn.fetch(
                        "SELECT id, session_id, agent_identity, content FROM conversations WHERE id = ANY($1::bigint[])",
                        ids)
            for row in provider._run(_fetch(), timeout=15):
                if row["agent_identity"] != owner:
                    foreign += 1
                rows_by_id[int(row["id"])] = (ax._session_key(row["session_id"]), (row["content"] or "")[:120])
        span_hits = [rows_by_id[i] for i in turn_ids if i in rows_by_id]
        all_hits = span_hits + [rows_by_id[i] for i in pointer_ids if i in rows_by_id]
        ev_sessions = set(q.get("answer_session_ids") or [])
        ev_turns = [(sid, (t.get("content") or "")[:120])
                    for sid, sess in zip(q["haystack_session_ids"], q["haystack_sessions"])
                    for t in sess if t.get("has_answer")]

        def _recall(hits):
            sessions = {h[0] for h in hits}
            turns = set(hits)
            return ((len(ev_sessions & sessions) / len(ev_sessions)) if ev_sessions else None,
                    (sum(1 for e in ev_turns if e in turns) / len(ev_turns)) if ev_turns else None)

        s_rec, t_rec = _recall(span_hits)
        sp_rec, tp_rec = _recall(all_hits)
        full_prefixes = {rows_by_id[i][1] for i in full_ids if i in rows_by_id}
        row = {
            "question_id": qid, "question_type": q["question_type"], "phase": phase,
            "injected_sha256": hashlib.sha256(injected.encode()).hexdigest(),
            "injected_chars": len(injected),
            "injected_tokens": count_tokens(injected) if injected else 0,
            "token_cap": injection_token_cap(provider.config.max_tokens),
            "injected_turn_ids": turn_ids, "full_span_ids": full_ids, "neighbor_span_ids": neighbor_ids,
            "pointer_turn_ids": pointer_ids, "foreign_owner_turns": foreign,
            "evidence_session_recall": s_rec, "evidence_turn_recall": t_rec,
            "evidence_session_recall_with_pointers": sp_rec, "evidence_turn_recall_with_pointers": tp_rec,
            "prefetch_latency_s": latency,
            "prefetch_timed_out": getattr(provider, "prefetch_timeouts", 0) > timeouts0,
        }
        row.update(gold_window_flags(q, full_prefixes, flags.get("span_window") == "match"))
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    print(f"{phase}: wrote {path.name}", flush=True)


def _subset(rows_by_q: dict, base: dict, qids: list) -> dict:
    rows = [rows_by_q[q] for q in qids if q in rows_by_q]
    brows = [base[q] for q in qids if q in base]
    out = {"questions": len(qids), "traced": len(rows),
           "all_gold_sessions_in_spans": sum(1 for r in rows if r.get("evidence_session_recall") == 1.0),
           "all_gold_turns_in_spans": sum(1 for r in rows if r.get("evidence_turn_recall") == 1.0),
           "all_gold_turns_in_spans_or_pointers": sum(1 for r in rows if r.get("evidence_turn_recall_with_pointers") == 1.0),
           "mean_turn_recall_spans": ax._mean([r.get("evidence_turn_recall") for r in rows]),
           "base_mean_turn_recall_spans": ax._mean([r.get("evidence_turn_recall") for r in brows])}
    up = down = 0
    for q in qids:
        if q in rows_by_q and q in base:
            a, b = rows_by_q[q].get("evidence_turn_recall"), base[q].get("evidence_turn_recall")
            if a is not None and b is not None:
                up += a > b
                down += a < b
    out.update({"turn_recall_up_vs_base": up, "turn_recall_down_vs_base": down})
    return out


def subsets(failure: dict, triage: dict, base: dict) -> dict:
    buckets = (failure.get("result") or {}).get("buckets") or {}
    past = [r["question_id"] for r in triage.get("questions") or []
            if r.get("category") == "answer_past_600_char_span_window"]
    residual = {t: sorted(q for q, r in base.items() if r.get("question_type") == t
                          and r.get("evidence_session_recall") not in (1.0, None))
                for t in ("temporal-reasoning", "multi-session")}
    return {"present_session_missing_turn": list((buckets.get("gold_session_present_gold_turn_missing") or {}).get("question_ids") or []),
            "temporal_residual": residual["temporal-reasoning"],
            "multi_session_residual": residual["multi-session"],
            "answer_past_window": past}


def summarize_rows(traces: dict, failure: dict, triage: dict) -> dict:
    import lme_recall_first_exit as rf

    base = traces.get("base") or {}
    subs = subsets(failure, triage, base)
    out: dict = {"subset_sizes": {k: len(v) for k, v in subs.items()}, "phases": {}}
    for phase in phases():
        rows_by_q = traces.get(phase)
        if not rows_by_q:
            out["phases"][phase] = "not run"
            continue
        rows = list(rows_by_q.values())
        by_type = ax._group(rows_by_q, lambda q, r: r.get("question_type") or "unknown")
        lat = [r.get("prefetch_latency_s") for r in rows]
        entry: dict = {
            "flags": arm_flags(phase),
            "completeness": ax.completeness(rows),
            "completeness_by_type": {t: ax.completeness(list(g.values())) for t, g in sorted(by_type.items())},
            "mean_full_spans": ax._mean([len(r.get("full_span_ids") or []) for r in rows], 3),
            "mean_neighbor_spans": ax._mean([len(r.get("neighbor_span_ids") or []) for r in rows], 3),
            "over_cap": sum(1 for r in rows if r.get("injected_tokens", 0) > r.get("token_cap", 0)),
            "max_injected_tokens": max((r.get("injected_tokens", 0) for r in rows), default=0),
            "foreign_owner_turns": sum(int(r.get("foreign_owner_turns") or 0) for r in rows),
            "empty_injections": sum(1 for r in rows if not r.get("injected_chars")),
            "prefetch_timeouts": sum(1 for r in rows if r.get("prefetch_timed_out")),
            "prefetch_latency_s": {"p50": ax._pct(lat, 0.5), "p95": ax._pct(lat, 0.95), "max": max((x for x in lat if x is not None), default=None)},
            "baseline_wrong_answers": rf.wrong_answer_completeness(rows_by_q, failure),
            "subsets": {k: _subset(rows_by_q, base, v) for k, v in subs.items()},
        }
        past = [rows_by_q[q] for q in subs["answer_past_window"] if q in rows_by_q]
        entry["subsets"]["answer_past_window"].update({
            "gold_full_span_turns": sum(int(r.get("gold_full_span_turns") or 0) for r in past),
            "gold_answer_in_rendered_window": sum(int(r.get("gold_answer_in_rendered_window") or 0) for r in past),
            "questions_with_answer_in_rendered_window": sum(1 for r in past if r.get("gold_answer_in_rendered_window")),
        })
        entry["answer_in_rendered_window_all"] = {
            "gold_full_span_turns": sum(int(r.get("gold_full_span_turns") or 0) for r in rows),
            "gold_answer_in_rendered_window": sum(int(r.get("gold_answer_in_rendered_window") or 0) for r in rows),
            "questions_lost_vs_base": sum(1 for q, r in rows_by_q.items() if q in base
                                          and int(base[q].get("gold_answer_in_rendered_window") or 0)
                                          > int(r.get("gold_answer_in_rendered_window") or 0)),
            "questions_gained_vs_base": sum(1 for q, r in rows_by_q.items() if q in base
                                            and int(base[q].get("gold_answer_in_rendered_window") or 0)
                                            < int(r.get("gold_answer_in_rendered_window") or 0)),
        }
        only = list((((failure.get("result") or {}).get("buckets") or {}).get("gold_session_pointer_only") or {})
                    .get("question_ids") or [])
        traced = [q for q in only if q in rows_by_q and q in base]
        ptr_q = [q for q in base if (base[q].get("evidence_turn_recall_with_pointers") or 0)
                 > (base[q].get("evidence_turn_recall") or 0)]
        entry["pointer_only_bucket"] = {
            "questions": len(only), "traced": len(traced),
            "all_gold_sessions_in_spans_base": sum(1 for q in traced if base[q].get("evidence_session_recall") == 1.0),
            "all_gold_sessions_in_spans": sum(1 for q in traced if rows_by_q[q].get("evidence_session_recall") == 1.0),
            "gold_turn_in_spans_questions_base": sum(1 for q in traced if (base[q].get("evidence_turn_recall") or 0) > 0),
            "gold_turn_in_spans_questions": sum(1 for q in traced if (rows_by_q[q].get("evidence_turn_recall") or 0) > 0),
            "all500_questions_with_pointer_only_gold_turn_in_base": len(ptr_q),
            "all500_gained_span_turn_recall": sum(1 for q in ptr_q if q in rows_by_q
                                                  and (rows_by_q[q].get("evidence_turn_recall") or 0)
                                                  > (base[q].get("evidence_turn_recall") or 0)),
        }
        types: dict = {}
        for q, r in rows_by_q.items():
            if q not in base or r.get("evidence_turn_recall") is None or base[q].get("evidence_turn_recall") is None:
                continue
            t = types.setdefault(r.get("question_type") or "unknown", {"turn_recall_spans_up_vs_base": 0,
                                                                       "turn_recall_spans_down_vs_base": 0})
            t["turn_recall_spans_up_vs_base"] += r["evidence_turn_recall"] > base[q]["evidence_turn_recall"]
            t["turn_recall_spans_down_vs_base"] += r["evidence_turn_recall"] < base[q]["evidence_turn_recall"]
        entry["turn_recall_moves_by_type"] = dict(sorted(types.items()))
        if phase != "base":
            entry.update(ax._vs_off(rows_by_q, base))
            entry.update(rf.completeness_moves(rows_by_q, base))
            entry["vs_base_by_type"] = {t: ax._vs_off(g, base) for t, g in sorted(by_type.items())}
        out["phases"][phase] = entry
    return out


traces_ref: dict = {}


def verdict(summary: dict) -> dict:
    """Falsification rule: flower wins only if it beats sql_next_k2 and every packer-only lever on
    mean turn recall (spans) with no over-cap injection and p95 within 1.5x of base."""
    ph = summary.get("phases") or {}

    def score(name):
        e = ph.get(name)
        return (e.get("completeness") or {}).get("mean_turn_recall_spans") if isinstance(e, dict) else None

    fl = ph.get("flower_next_k2")
    base = ph.get("base")
    if not isinstance(fl, dict) or not isinstance(base, dict):
        return {"flower_wins": None, "reason": "not run"}
    rivals = {n: score(n) for n in ("sql_next_k2", "pointer_promote", "match_window")}
    def sess(name):
        e = ph.get(name)
        return (e.get("completeness") or {}).get("gold_sessions_all_in_spans") if isinstance(e, dict) else None

    sql = score("sql_next_k2")
    beats = all(score("flower_next_k2") is not None and v is not None and score("flower_next_k2") > v
                for v in rivals.values()) and sess("flower_next_k2") is not None and sess("sql_next_k2") is not None \
        and sess("flower_next_k2") > sess("sql_next_k2")
    p95_ok = (fl["prefetch_latency_s"]["p95"] or 0) <= 1.5 * (base["prefetch_latency_s"]["p95"] or 0)
    wins = bool(beats and fl["over_cap"] == 0 and p95_ok)
    return {"flower_wins": wins,
            "verdict": ("AGE wins: flower +-2 beats SQL +-2 and the packer-only levers" if wins else
                        "AGE does not win: flower +-2 does not beat SQL +-2 on gold-in-spans and turn recall "
                        "without over cap or a p95 blowout, so the flower stays pane/topology only and the SQL "
                        "window is the candidate"),
            "flower_identical_injections_vs_sql": sum(1 for q, r in (traces_ref.get("flower_next_k2") or {}).items()
                                                      if q in (traces_ref.get("sql_next_k2") or {}) and r["injected_sha256"]
                                                      == traces_ref["sql_next_k2"][q]["injected_sha256"])
            if traces_ref else None,
            "flower_vs_sql_gold_sessions_all_in_spans": [sess("flower_next_k2"), sess("sql_next_k2")],
            "sql_mean_turn_recall_spans": sql,
            "flower_mean_turn_recall_spans": score("flower_next_k2"), "rivals": rivals,
            "flower_over_cap": fl["over_cap"], "flower_p95_within_1_5x_base": p95_ok}


CYPHER = {
    "hop1": "SELECT count(*) FROM cypher('{g}', $$ MATCH (t:Turn {{turn_id: {tid}}})-[:NEXT]-(n:Turn) RETURN n.turn_id $$) AS (x agtype)",
    "hop2": "SELECT count(*) FROM cypher('{g}', $$ MATCH (t:Turn {{turn_id: {tid}}})-[:NEXT*1..2]-(n:Turn) RETURN n.turn_id $$) AS (x agtype)",
}


def cypher_probe(seeds: int, timeout_ms: int) -> dict:
    """Time Cypher NEXT hops vs the label-table SQL the flower arm uses, on base-trace seed turns."""
    import asyncio

    import asyncpg

    from hermes_librarian.store import Store

    base = ax._load_jsonl(trace_path("base"))
    tids = [r["full_span_ids"][0] for r in base.values() if r.get("full_span_ids")][:seeds]
    dsn = os.environ["HYBRID_AGE_DSN"]

    async def _go():
        out: dict = {"seeds": len(tids), "statement_timeout_ms": timeout_ms, "hop1_s": [], "hop2_s": [],
                     "hop1_timeouts": 0, "hop2_timeouts": 0, "label_sql_hop2_s": []}
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute("LOAD 'age'; SET search_path = ag_catalog, public;")
            await conn.execute(f"SET statement_timeout = {int(timeout_ms)}")
            for tid in tids:
                for hop in ("hop1", "hop2"):
                    t0 = time.monotonic()
                    try:
                        await conn.fetchval(CYPHER[hop].format(g="hermes_knowledge", tid=int(tid)))
                        out[f"{hop}_s"].append(round(time.monotonic() - t0, 3))
                    except asyncpg.QueryCanceledError:
                        out[f"{hop}_timeouts"] += 1
        finally:
            await conn.close()
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=1)
        try:
            store = Store(pool)
            for tid in tids:
                t0 = time.monotonic()
                await store.flower_window([int(tid)], 2, None)
                out["label_sql_hop2_s"].append(round(time.monotonic() - t0, 3))
        finally:
            await pool.close()
        for k in ("hop1_s", "hop2_s", "label_sql_hop2_s"):
            out[k[:-2] + "_p50_s"] = ax._pct(out[k], 0.5)
            out[k[:-2] + "_max_s"] = max(out[k], default=None)
        return out

    res = asyncio.run(_go())
    (lme_paths.TRACE_DIR / "sprint9_cypher_probe.json").write_text(json.dumps(res) + "\n")
    return res


def crowding_check(cap_1080: dict, before: dict, after: dict) -> dict:
    """Phase A: turn-recall losses of a raised-cap trace against the served cap, before and after the
    reserve-slice fix (losses should vanish: a bigger budget must never drop a full span)."""
    def moves(rows):
        common = [q for q in rows if q in cap_1080 and rows[q].get("evidence_turn_recall") is not None
                  and cap_1080[q].get("evidence_turn_recall") is not None]
        return {"compared": len(common),
                "turn_recall_down_vs_cap_1080": sum(1 for q in common if rows[q]["evidence_turn_recall"] < cap_1080[q]["evidence_turn_recall"]),
                "turn_recall_up_vs_cap_1080": sum(1 for q in common if rows[q]["evidence_turn_recall"] > cap_1080[q]["evidence_turn_recall"]),
                "mean_turn_recall_spans": ax._mean([rows[q]["evidence_turn_recall"] for q in common]),
                "over_cap": sum(1 for r in rows.values() if r.get("injected_tokens", 0) > r.get("token_cap", 0))}
    return {"before_fix": moves(before), "after_fix": moves(after)}


def summarize(out: Path, failure: Path, triage: Path, ref_trace, git_sha: str,
              capsweep_before: Path | None = None, capsweep_after: Path | None = None) -> None:
    traces = {p: ax._load_jsonl(trace_path(p)) for p in phases()}
    fa = json.loads(Path(failure).read_text())
    tr = json.loads(Path(triage).read_text())
    summary = summarize_rows(traces, fa, tr)
    global traces_ref
    traces_ref = traces
    ref = ax._load_jsonl(ref_trace) if ref_trace and str(ref_trace) else {}
    base = traces.get("base") or {}
    common = [q for q in base if q in ref]
    probe_path = lme_paths.TRACE_DIR / "sprint9_cypher_probe.json"
    probe = json.loads(probe_path.read_text()) if probe_path.exists() else "not run"
    if isinstance(probe, dict):
        probe = {k: v for k, v in probe.items() if not isinstance(v, list)}
    doc = {
        "what": "Sprint 9 free packer vs flower ablation at the served 1080-token cap, retrieval only (no model calls)",
        "git_sha": git_sha,
        "machine": os.environ.get("LME_MACHINE", "not recorded"),
        "database": "reused *_eval database (V26-V27 applied for the run, restored to exact V25 afterwards)",
        "defaults_changed": False,
        "inputs": {"failure_analysis": Path(failure).name, "reader_triage": Path(triage).name,
                   "base_reference_trace": Path(ref_trace).name if ref_trace and str(ref_trace) else None},
        "base_vs_cap_sweep_cap_1080": {"compared": len(common), "identical_injected_sha256": sum(
            1 for q in common if base[q]["injected_sha256"] == ref[q].get("injected_sha256"))},
        "git_sha_note": "arms ran at 680c411; the later flower_window owner fix changes nothing on this DB "
                        "(0 of 217,536 NEXT edges cross owners, turn ids unique), and pointer_promote and "
                        "combo_sqlk2_promote_window were rerun after the paste-span parser fix",
        "framing": {
            "flower_vs_sql": "binary verdict: AGE wins only if flower +-2 beats SQL +-2 on gold sessions in spans "
                             "and turn recall without over cap or a p95 blowout; a tie or SQL win keeps the flower "
                             "pane/topology only and makes the SQL window the candidate",
            "pointer_promote_and_match_window": "scored on their own buckets (gold_session_pointer_only; the 12 "
                                                "answer_past_600_char_span_window questions), not as AGE support",
            "phase_a_crowding": "crowding check of the reserve-slice fix on the raised-cap sweep; not a flower vote",
        },
        "cypher_probe": probe,
        "phase_a_crowding_check": ({f"cap_{c}": crowding_check(
            ax._load_jsonl(Path(capsweep_before) / "capsweep_cap_1080.jsonl"),
            ax._load_jsonl(Path(capsweep_before) / f"capsweep_cap_{c}.jsonl"),
            ax._load_jsonl(Path(capsweep_after) / f"capsweep_cap_{c}.jsonl")) for c in (2000, 4000)}
            if capsweep_before and capsweep_after else "not run"),
        "combos": {k: list(v) for k, v in COMBOS.items()},
        **summary,
        "falsification": verdict(summary),
        "spend_usd": 0,
        "notes": ["Traces hold question ids, turn ids, hashes and numbers only; no dataset text, no owner ids.",
                  "Every phase runs at the served cap (max_tokens 1200, cap 1080); no Sprint 9 flag is a default.",
                  "*_vs_off fields compare against base.",
                  "Residual subsets are base questions of that type without every gold session in the spans.",
                  "answer_past_window counts gold has_answer turns rendered as full spans and whether the gold "
                  "answer (reader-triage rule) is inside the rendered 600-character window.",
                  "baseline_wrong_answers uses the 169 gpt-4o-judged wrong answers of the Sprint 8 failure analysis."],
    }
    Path(out).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--phase", choices=phases(), required=True)
    r.add_argument("--limit", type=int, default=None)
    c = sub.add_parser("cypher-probe")
    c.add_argument("--seeds", type=int, default=10)
    c.add_argument("--timeout-ms", type=int, default=20000)
    s = sub.add_parser("summarize")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--failure-analysis", type=Path, required=True)
    s.add_argument("--reader-triage", type=Path, required=True)
    s.add_argument("--reference-trace", type=Path, default=None)
    s.add_argument("--git-sha", default="not recorded")
    s.add_argument("--capsweep-before", type=Path, default=None, help="trace dir of the Sprint 8b cap sweep")
    s.add_argument("--capsweep-after", type=Path, default=None, help="trace dir of the cap sweep rerun with the fix")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.phase, args.limit)
    elif args.cmd == "cypher-probe":
        print(json.dumps(cypher_probe(args.seeds, args.timeout_ms)))
    else:
        summarize(args.out, args.failure_analysis, args.reader_triage, args.reference_trace, args.git_sha,
                  args.capsweep_before, args.capsweep_after)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
