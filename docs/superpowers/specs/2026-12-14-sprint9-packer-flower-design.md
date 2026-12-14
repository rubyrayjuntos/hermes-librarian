# Sprint 9: packer vs flower ablation at the served 1080-token cap (2026-12-14)

Status: measured, no default changed. Ray rules on defaults (ROADMAP open decisions).
Results: [docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json](../../../docs/evals/longmemeval/500_run/artifacts/committed/2026-12-14-sprint9-packer-flower-exit.json).

## Why

Ray's research note (Postgres AGE memory improvements.md) ranks bounded flower expansion first.
Sprint 8b's free cap sweep also lost span turn recall on 32 questions at cap 2000 and 29 at cap 4000.
This sprint root-causes that loss, then runs one free head-to-head inside the served cap: the flower
against packer-only levers. Every new behaviour is a config flag that defaults off.

## Phase A: crowding check at raised caps (not a flower vote)

Mechanism: the reserve pass sized its slice as token_budget * 0.3. Above the served cap the slice
grows with the budget, fills all full_span_cap 4 slots in global rank order, and the grounded-first
bucket pass never runs, so user turns that held a full span at 1080 become pointers. Every lost turn
was a full span at 1080 and still among the selected hits (diagnostic, local).

Fix: reserve_budget = min(token_budget, 1080) * 0.3. Served behaviour is unchanged because the served
cap is at most 1080; the Sprint 9 base is byte-identical to the Sprint 8b cap_1080 trace on 500/500.

## Phase B: arms (all cap 1080, vector_k 12, recall-first main)

| flag (default) | arm |
|---|---|
| none | base |
| neighbor_source flower, neighbor_radius 2 | flower_next_k2: seed turns, then 1-2 NEXT hops on the Session/Turn flower, neighbours packed by query cosine instead of prev/next; no MERGE |
| neighbor_radius 2 (source sql) | sql_next_k2: the same window over conversations ordered (ts, id); control |
| pointer_promote true | the best turn of a pointer-only session takes the lowest-scoring full span |
| span_window match | a full span renders the 600 characters around the best query match, not the head |

The flower arm reads the AGE label tables with SQL (GIN seed probes, NEXT start/end indexes) instead of
Cypher. Cypher MATCH on 241k Turn vertices measured a p50 of 1.957 s for one hop of one seed, close to
the 2 s prefetch_timeout_s; the label-table hop 2 p50 is 0.004 s (cypher_probe).

Combos, chosen after the single arms: combo_sqlk2_window (SQL window + match window) and
combo_sqlk2_promote_window (SQL window + pointer promotion + match window).

## Decision rules

- Flower vs SQL is binary: AGE wins only if flower +-2 beats SQL +-2 on gold sessions in spans and on
  turn recall, with no over-cap injection and p95 within 1.5x of base. A tie or a SQL win means the
  flower stays pane/topology only and the SQL window is the candidate.
- Pointer promotion and match window are scored on their own buckets: the 21 gold_session_pointer_only
  questions, and the 12 answer_past_600_char_span_window questions (does the answer now fall inside
  the rendered window).

## Framing

1. Flower vs SQL +-2 is the binary verdict (rule above).
2. Pointer promotion and match window are each scored on their own buckets, not as support for AGE.
3. The cap sweep after the fix is the crowding check, not a flower vote.

## Outcome (see the exit JSON for every number)

- Binary verdict: flower and SQL +-2 injected byte-identical blocks on 500/500 questions: a tie, so AGE does not win; the flower stays pane/topology only and the SQL window is the candidate.
- The SQL window raises gold sessions in spans (381 to 409) with a small mean turn recall cost
  (0.7354 to 0.7301) and type drops on single-session-assistant and single-session-user.
- Pointer promotion, on its own bucket: 18 of the 21 gold_session_pointer_only questions get every gold session into the spans (0 at base), but questions in that bucket with a gold turn in the spans fall from 15 to 12, and overall mean turn recall falls from 0.7354 to 0.6653.
- Match window, on its own bucket: the answer falls inside the rendered window for 10 of the 12 past-window questions (2 at base), with recall unchanged.
