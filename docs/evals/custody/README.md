# Custody protocol and offline harness (HM-00E.1a, #235)

Status: protocol and offline harness only. This is not an approval, not a benchmark, and not evidence for any KPI. No comparative run is authorized. A manifest with any pending decision cannot produce a passing result.

## Scope

- `manifest.v0.1.json`: the protocol manifest. Pins the fixture hash, candidate arms, concurrency, repeats, budgets, cases, fault counts and decision states.
- `harness/custody_harness/`: synthetic generator, independent checker, budget arithmetic, manifest validation and pass eligibility, planted-fault fixtures, and a self-test.
- `samples/harness-selftest.json`: output of the harness self-test. It validates the checker against oracle-derived fixtures. It says nothing about any candidate.
- Tests: `tests/evals/test_custody_harness.py` (deterministic witnesses) and `tests/property/test_custody_harness_properties.py` (Hypothesis, database-independent).

Out of scope: candidate implementations (A, B), runtime prototypes, production comparisons, live database use and any generative-model call.

## Run

```
cd docs/evals/custody/harness
python -m custody_harness.selftest          # regenerates samples/harness-selftest.json
cd ../../../..
pytest tests/evals tests/property/test_custody_harness_properties.py -q -p no:warnings
```

Both commands are offline. They need no database, network or model.

## Pending decisions

| Decision | Status | Proposed value |
| --- | --- | --- |
| input_limits_and_retry_equality | proposed | 1–8000 code points; oversize declined, never clipped. Retry equal iff owner, scope, key and payload SHA-256 match; otherwise `key_conflict`; no time window |
| transaction_model | open | A (durable staging) vs B (direct commit); not selected here |
| receipt_and_retry_key_format | proposed | caller key 1–128 chars `[A-Za-z0-9._:-]`; receipt `rcpt_` + 32 hex from a CSPRNG |
| retention | open | not set; blocks HM-00E.2 |
| authority_and_disclosure | proposed | check grant and scope on every operation, including status; foreign, revoked, out-of-scope and nonexistent receipts get an identical denial |
| measurement_artifact_location | proposed | `docs/evals/custody/`; `runs/` only after approval |
| deadlines | open | not set; required before any run |
| budgets | proposed, not approved | p95 added latency ≤5 ms (c=1) and ≤10 ms (c=8); throughput ≥0.90; CPU extra ≤0.10; retained ≤1024 B/record; 0 generative requests per 1000 default writes |

A run may pass only when every decision is `decided`, the runtime metadata is complete (`host`, `database`, `durability`, `inference`, `revision`, `fixture_sha256`) and the runtime fixture hash matches the manifest. `pass_eligibility` enforces this.

## Stop rules

- Stop if any decision is still `open` or `proposed` when a run is requested.
- Stop if the fixture hash does not match `generator.fixture_sha256(seed, writes)`.
- Stop if a checker check has a zero or missing denominator. The verdict is UNKNOWN, never PASS.
- Stop if the inference counter is missing. Zero generative calls cannot be claimed from an uninstrumented run.

## False-pass risks (known)

- Self-test fixtures are derived from the same oracle the checker encodes. They show the checker detects planted faults, not that it detects faults it was not designed for.
- The budget tolerances are proposed and have not been measured on any hardware. Boundary tests prove the arithmetic, not the threshold choice.
- Fixture hash pins the generator output, not the harness code. A change to `checker.py` is not caught by the hash.
- Passing the offline suite proves nothing about the runtime. Only a later, approved run can produce a result.

## Rollback

Delete `docs/evals/custody/`, `tests/evals/`, and `tests/property/test_custody_harness_properties.py`. Nothing else in the repository imports them.
