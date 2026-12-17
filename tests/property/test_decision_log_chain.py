"""Decision-log hash chain (feasibility report §9/§14): pure functions, no database.

Properties:
- any batch sequence chained onto any head verifies;
- editing any field, dropping a row or swapping two rows is caught;
- a JSON round trip of the rows (what JSONB storage does) keeps every hash;
- clean_meta only ever keeps flat scalars, and is idempotent;
- every scope-envelope field is covered by the hash, and distinct (tenant, scope kind,
  scope) triples never share a chain partition.
"""
from __future__ import annotations

import dataclasses
import datetime
import json

from hypothesis import given, settings
from hypothesis import strategies as st

from castellan_hermes.decision_log import (
    ACTIONS,
    SCOPE_KINDS,
    Decision,
    Scope,
    chain_rows,
    clean_meta,
    entry_hash,
    partition_id,
    verify_chain,
)

UTC = datetime.timezone.utc

scalars = st.one_of(
    st.none(), st.booleans(), st.integers(min_value=-(2**53), max_value=2**53),
    st.floats(allow_nan=True, allow_infinity=True), st.text(max_size=200),
    st.lists(st.integers(), max_size=3), st.dictionaries(st.text(max_size=5), st.integers(), max_size=2),
)
metas = st.dictionaries(st.text(max_size=70), scalars, max_size=6)
times = st.datetimes(
    min_value=datetime.datetime(2020, 1, 1), max_value=datetime.datetime(2040, 1, 1),
    timezones=st.just(UTC),
)
decisions = st.builds(
    lambda action, target, meta, at, eid: Decision(
        owner="o", action=action, target_ref=target, meta=clean_meta(meta),
        created_at=at, enqueued_mono=0.0, event_id=str(eid),
    ),
    st.sampled_from(sorted(ACTIONS)),
    st.one_of(st.none(), st.text(max_size=40)),
    metas,
    times,
    st.uuids(),
)
batches = st.lists(st.lists(decisions, min_size=1, max_size=6), min_size=1, max_size=5)


def _build(owner: str, batch_list):
    rows: list = []
    for batch in batch_list:
        head = (rows[-1]["seq"], rows[-1]["entry_hash"]) if rows else None
        mine = [dataclasses.replace(d, owner=owner) for d in batch]
        rows.extend(chain_rows(Scope.personal(owner), head, mine, "hermes", "allow_all/1"))
    return rows


@given(batches, st.text(min_size=1, max_size=30))
@settings(max_examples=150)
def test_any_chain_built_in_batches_verifies(batch_list, owner):
    rows = _build(owner, batch_list)
    result = verify_chain(rows)
    assert result["ok"], result
    assert result["checked"] == len(rows)
    assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))
    assert result["head"] == rows[-1]["entry_hash"]


@given(batches)
@settings(max_examples=100)
def test_json_round_trip_keeps_hashes(batch_list):
    rows = _build("owner", batch_list)
    reloaded = []
    for r in rows:
        d = dict(r)
        d["meta"] = json.loads(json.dumps(d["meta"]))
        # Postgres hands timestamptz back as an aware datetime, possibly in another zone.
        d["created_at"] = r["created_at"].astimezone(datetime.timezone(datetime.timedelta(hours=-6)))
        reloaded.append(d)
    assert verify_chain(reloaded)["ok"]


FIELDS = ["owner", "principal", "action", "target_ref", "policy_id", "payload_hash",
          "meta", "created_at", "prev_hash", "entry_hash", "seq",
          # scope envelope, including the fields v1.9 leaves NULL
          "tenant_id", "subject_id", "scope_kind", "scope_id", "chain_partition_id",
          "event_id", "key_version", "anchor_epoch"]


@given(batches, st.data())
@settings(max_examples=200)
def test_editing_any_field_of_any_row_is_caught(batch_list, data):
    rows = _build("owner", batch_list)
    i = data.draw(st.integers(0, len(rows) - 1))
    field = data.draw(st.sampled_from(FIELDS))
    row = dict(rows[i])
    before = row[field]
    if field == "seq":
        row[field] = before + data.draw(st.integers(1, 5))
    elif field == "created_at":
        row[field] = before + datetime.timedelta(microseconds=data.draw(st.integers(1, 10**9)))
    elif field == "meta":
        row[field] = {**before, "tampered": True}
    elif field == "prev_hash" and before is None:
        row[field] = "0" * 64
    elif field in ("key_version", "anchor_epoch"):
        row[field] = (before or 0) + 1
    else:
        row[field] = (before or "") + "x"
    tampered = rows[:i] + [row] + rows[i + 1:]
    result = verify_chain(tampered)
    assert not result["ok"]
    assert result["bad_seq"] is not None


@given(batches, st.data())
@settings(max_examples=150)
def test_dropping_or_swapping_rows_is_caught(batch_list, data):
    rows = _build("owner", batch_list)
    if len(rows) < 2:
        return
    i = data.draw(st.integers(0, len(rows) - 2))
    dropped = rows[:i] + rows[i + 1:]
    assert not verify_chain(dropped)["ok"]
    swapped = list(rows)
    swapped[i], swapped[i + 1] = swapped[i + 1], swapped[i]
    assert not verify_chain(swapped)["ok"]


@given(metas)
def test_clean_meta_keeps_only_flat_scalars(meta):
    cleaned = clean_meta(meta)
    for key, value in cleaned.items():
        assert isinstance(key, str) and len(key) <= 64
        assert value is None or isinstance(value, (bool, int, float, str))
        if isinstance(value, str):
            assert len(value) <= 128
        if isinstance(value, float):
            assert value == value and abs(value) < 1e15
    assert clean_meta(cleaned) == cleaned
    assert json.loads(json.dumps(cleaned)) == cleaned


@given(batches)
@settings(max_examples=100)
def test_v19_rows_use_the_single_local_personal_scope(batch_list):
    rows = _build("alice", batch_list)
    for r in rows:
        assert r["tenant_id"] == "local" and r["tenant_id"] != r["owner"]
        assert r["scope_kind"] == "personal" and r["scope_id"] == r["owner"]
        assert r["subject_id"] is None and r["key_version"] is None and r["anchor_epoch"] is None
        assert r["chain_partition_id"] == partition_id("local", "personal", "alice")


triples = st.tuples(st.text(min_size=1, max_size=12), st.sampled_from(sorted(SCOPE_KINDS)),
                    st.text(min_size=1, max_size=12))


@given(triples, triples)
def test_distinct_scopes_never_share_a_partition(a, b):
    assert (partition_id(*a) == partition_id(*b)) == (a == b)


@given(batches, batches)
@settings(max_examples=60)
def test_two_owners_chains_do_not_interleave(a, b):
    rows = _build("alice", a) + _build("bob", b)
    for part in {r["chain_partition_id"] for r in rows}:
        assert verify_chain([r for r in rows if r["chain_partition_id"] == part])["ok"]
    assert not verify_chain(rows)["ok"]  # one verify over mixed partitions is refused


@given(batches, st.data(), st.integers(1, 5))
@settings(max_examples=150)
def test_backfilling_key_version_in_place_fails_verification(batch_list, data, version):
    """Spec §11 rule 4: key_version is forward-only. Stamping it onto a row that was
    already written (a backfill) must break the chain, for any row and any version."""
    rows = _build("alice", batch_list)
    i = data.draw(st.integers(0, len(rows) - 1))
    backfilled = list(rows)
    backfilled[i] = {**rows[i], "key_version": version}
    result = verify_chain(backfilled)
    assert not result["ok"]
    assert result["bad_seq"] == rows[i]["seq"]


@given(batches, batches, st.integers(1, 5))
@settings(max_examples=100)
def test_a_raw_prefix_then_keyed_rows_verifies(raw, keyed, version):
    """Forward-only: new rows carry key_version, old rows keep NULL, and the chain holds."""
    rows = _build("alice", raw)
    scope = Scope.personal("alice")
    for batch in keyed:
        head = (rows[-1]["seq"], rows[-1]["entry_hash"])
        new = chain_rows(scope, head, [dataclasses.replace(d, owner="alice") for d in batch],
                         "hermes", "allow_all/1")
        for r in new:  # re-link with the version stamped before hashing
            r["prev_hash"] = rows[-1]["entry_hash"]
            r["key_version"] = version
            r["entry_hash"] = entry_hash(r)
            rows.append(r)
    assert verify_chain(rows)["ok"]
    assert {r["key_version"] for r in rows[: sum(map(len, raw))]} == {None}
