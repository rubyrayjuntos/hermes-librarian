"""Owner pseudonyms and the meta allowlist (spec STEWARDSHIP_METRICS §8, §11 rule 4).

- the install key is created once (0600), reused, and overridable by env; bad keys raise;
- pseudonyms are deterministic per (key, tenant, salt, owner), never contain the owner,
  and change when any input changes (so a new salt unlinks);
- clean_meta keeps only allowlisted keys with allowed values and counts the rest.
"""
from __future__ import annotations

import os

import pytest
from hypothesis import given
from hypothesis import strategies as st

from hermes_librarian.decision_log import (
    _REF_LIST,
    _SRC_REF,
    KEY_ENV,
    META_SCHEMA,
    SRC_REF_MAX,
    Pseudonymizer,
    clean_meta,
    clean_meta_counted,
    load_or_create_key,
)

keys = st.binary(min_size=32, max_size=32)
names = st.text(min_size=1, max_size=40)
salts = st.text(alphabet="0123456789abcdef", min_size=32, max_size=32)


def test_key_is_created_once_private_and_reused(tmp_path, monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)
    path = tmp_path / "sub" / "decision_log.key"
    first = load_or_create_key(str(path))
    assert len(first) == 32
    assert (os.stat(path).st_mode & 0o777) == 0o600
    assert load_or_create_key(str(path)) == first


def test_env_key_wins_and_bad_keys_raise(tmp_path, monkeypatch):
    monkeypatch.setenv(KEY_ENV, "ab" * 32)
    assert load_or_create_key(str(tmp_path / "unused")) == bytes.fromhex("ab" * 32)
    assert not (tmp_path / "unused").exists()
    monkeypatch.setenv(KEY_ENV, "ab" * 16)
    with pytest.raises(ValueError):
        load_or_create_key(str(tmp_path / "unused"))
    monkeypatch.delenv(KEY_ENV)
    bad = tmp_path / "bad.key"
    bad.write_text("zz")
    with pytest.raises(ValueError):
        load_or_create_key(str(bad))


@given(keys, names, salts)
def test_pseudonym_is_stable_and_hides_the_owner(key, owner, salt):
    pz = Pseudonymizer(key)
    a = pz.pseudonym("local", owner, salt)
    assert a == Pseudonymizer(key).pseudonym("local", owner, salt)
    assert a.startswith("p1:") and len(a) == 3 + 64
    if len(owner) >= 4:
        assert owner not in a
    assert pz.lookup_id("local", owner) != a


@given(keys, keys, names, names, salts, salts)
def test_any_changed_input_changes_the_pseudonym(k1, k2, o1, o2, s1, s2):
    base = Pseudonymizer(k1).pseudonym("local", o1, s1)
    assert (Pseudonymizer(k2).pseudonym("local", o1, s1) == base) == (k1 == k2)
    assert (Pseudonymizer(k1).pseudonym("local", o2, s1) == base) == (o1 == o2)
    assert (Pseudonymizer(k1).pseudonym("local", o1, s2) == base) == (s1 == s2)
    assert Pseudonymizer(k1).pseudonym("other", o1, s1) != base


anything = st.one_of(st.none(), st.booleans(), st.integers(), st.floats(), st.text(max_size=50),
                     st.lists(st.integers(), max_size=2),
                     st.lists(st.one_of(st.text(max_size=20), st.from_regex(
                         r"^([0-9]{1,6}|mem:[0-9]{1,6}|doc:[0-9]{1,6})$", fullmatch=True)), max_size=40))
any_meta = st.dictionaries(
    st.one_of(st.sampled_from(sorted(META_SCHEMA)), st.text(max_size=12)), anything, max_size=8)


@given(any_meta)
def test_clean_meta_is_an_allowlist(meta):
    cleaned, dropped = clean_meta_counted(meta)
    assert set(cleaned) <= set(META_SCHEMA)
    assert dropped == len(meta) - len(cleaned)
    for key, value in cleaned.items():
        rule = META_SCHEMA[key]
        if isinstance(rule, frozenset):
            assert value in rule  # no free text, ever
        elif rule is float:
            assert isinstance(value, float)
        elif rule is _REF_LIST:  # src: bounded, ref-shaped strings only, never content
            assert isinstance(value, list) and len(value) <= SRC_REF_MAX
            assert all(isinstance(v, str) and _SRC_REF.match(v) for v in value)
        else:
            assert type(value) is rule
    assert clean_meta(cleaned) == cleaned


def test_free_text_in_an_enum_key_is_dropped():
    cleaned, dropped = clean_meta_counted({"reason": "user said my password is hunter2",
                                           "role": "user", "chars": 12})
    assert cleaned == {"role": "user", "chars": 12}
    assert dropped == 1


def test_concurrent_first_use_agrees_on_one_complete_key(tmp_path, monkeypatch):
    """Codex review on PR 215: readers must never see a half-written key file."""
    import multiprocessing as mp

    monkeypatch.delenv(KEY_ENV, raising=False)
    path = str(tmp_path / "race" / "decision_log.key")
    ctx = mp.get_context("fork")
    with ctx.Pool(8) as pool:
        keys = pool.map(load_or_create_key, [path] * 32)
    assert len(set(keys)) == 1 and len(keys[0]) == 32
    assert sorted(p.name for p in (tmp_path / "race").iterdir()) == ["decision_log.key"]
