# D2 conformance evidence — PR #332

Maintainer standard (2026-12-19): a result counts only with the exact
rerun command, the committed output artifact, and the SHA it ran at.
Inline numbers without that did not happen. This file is that artifact
for D2 (#313, criteria #327, Tasks #322–#325).

## Candidate

- Branch: `feat/d2-castellan-operations`
- Candidate SHA: `9928f90c4713d5fb485f4b8b1b7036a09cc37a01`
- Date (UTC): 2026-12-19T22:44:57Z
- Environment: Python 3.12.3, Linux 7.0.0-58-generic, pytest 9.2.0 (venv)

## Exact rerun command

From a clean checkout of the candidate SHA:

```bash
python3 -m venv /tmp/d2venv
/tmp/d2venv/bin/pip install pytest pytest-asyncio hypothesis asyncpg 'psycopg[binary]' openai tiktoken pyyaml
/tmp/d2venv/bin/python -m pytest tests/test_castellan_conformance.py tests/test_castellan_operations.py -v
```

Expected: `29 passed`, exit code 0. No database, network service, or
API key required; tests run against a fake store. Live-DB durability
is explicitly not claimed by this evidence.

## Full output (verbatim)

```
/tmp/d2venv/lib/python3.12/site-packages/pytest_asyncio/plugin.py:306: PytestDeprecationWarning: The configuration option "asyncio_default_fixture_loop_scope" is unset.
The event loop scope for asynchronous fixtures will default to the fixture scope. Future versions of pytest-asyncio will default the loop scope for asynchronous fixtures to "function" scope. Set the default fixture loop scope explicitly in order to avoid unexpected behavior in the future. Valid fixture loop scopes are: "function", "class", "module", "package", "session". Set it to "fixture-scope" to keep the current behavior.

  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /tmp/d2venv/bin/python
cachedir: .pytest_cache
hypothesis profile 'default'
rootdir: /home/hatch/workspace/sprint1-fresh
configfile: pyproject.toml
plugins: anyio-4.16.0, asyncio-1.5.0, hypothesis-6.177.1
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collecting ... collected 29 items

tests/test_castellan_conformance.py::test_examples_cover_exactly_the_seven_operations PASSED [  3%]
tests/test_castellan_conformance.py::test_example_scenario_shapes_and_vocabulary PASSED [  6%]
tests/test_castellan_conformance.py::test_unavailable_and_unconfirmed_shapes PASSED [ 10%]
tests/test_castellan_operations.py::test_remember_durable_with_provenance_metadata PASSED [ 13%]
tests/test_castellan_operations.py::test_remember_retry_converges_and_changed_payload_conflicts PASSED [ 17%]
tests/test_castellan_operations.py::test_concurrent_identical_retries_converge_on_one_row PASSED [ 20%]
tests/test_castellan_operations.py::test_receipt_resolves_under_new_handle_and_policy PASSED [ 24%]
tests/test_castellan_operations.py::test_remember_store_failure_is_unconfirmed_not_rejected PASSED [ 27%]
tests/test_castellan_operations.py::test_remember_validation_rejects_before_storage[kw0] PASSED [ 31%]
tests/test_castellan_operations.py::test_remember_validation_rejects_before_storage[kw1] PASSED [ 34%]
tests/test_castellan_operations.py::test_remember_validation_rejects_before_storage[kw2] PASSED [ 37%]
tests/test_castellan_operations.py::test_remember_validation_rejects_before_storage[kw3] PASSED [ 41%]
tests/test_castellan_operations.py::test_remember_validation_rejects_before_storage[kw4] PASSED [ 44%]
tests/test_castellan_operations.py::test_remember_validation_rejects_before_storage[kw5] PASSED [ 48%]
tests/test_castellan_operations.py::test_status_shape_and_foreign_indistinguishable_from_missing PASSED [ 51%]
tests/test_castellan_operations.py::test_get_returns_provenance_and_basis_by_origin PASSED [ 55%]
tests/test_castellan_operations.py::test_status_and_get_store_failure_is_unavailable PASSED [ 58%]
tests/test_castellan_operations.py::test_recall_ranked_counts_and_provenance PASSED [ 62%]
tests/test_castellan_operations.py::test_recall_max_items_and_max_bytes_whole_item_prefix PASSED [ 65%]
tests/test_castellan_operations.py::test_recall_budget_exhausted_empty_and_unavailable_are_distinct PASSED [ 68%]
tests/test_castellan_operations.py::test_recall_counts_utf8_bytes_and_never_counts_foreign PASSED [ 72%]
tests/test_castellan_operations.py::test_recall_validation PASSED        [ 75%]
tests/test_castellan_operations.py::test_flush_reports_zero_pending_but_unsettled_without_capture PASSED [ 79%]
tests/test_castellan_operations.py::test_two_clients_are_isolated PASSED [ 82%]
tests/test_castellan_operations.py::test_missing_operation_grant_is_denied PASSED [ 86%]
tests/test_castellan_operations.py::test_copied_handle_and_forged_caller_are_denied PASSED [ 89%]
tests/test_castellan_operations.py::test_revocation_denies_next_call_and_closed_handle_denies PASSED [ 93%]
tests/test_castellan_operations.py::test_pack_injection_defaults_are_8_by_400_and_byte_identical PASSED [ 96%]
tests/test_castellan_operations.py::test_pack_injection_custom_arguments_byte_identical PASSED [100%]

============================== 29 passed in 3.16s ==============================
```

Exit code: 0
