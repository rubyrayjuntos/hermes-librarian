"""Install/uninstall ownership properties. Plan: docs/ops/install-lifecycle.md.

Two groups:

* The leftover detector in ``scripts/ci_install_lifecycle.py`` (pure parts):
  no false findings on an unchanged home, one finding per new tree, and a
  strict known-findings list.
* Install-then-uninstall of the user's own config and env files, with the
  real functions the installer and uninstaller call. Where v1.7.0 does not
  restore the user's state, the test is ``xfail(strict=True)``: it fails the
  suite the day the bug is fixed, so the marker has to come off with the fix.
"""
from __future__ import annotations

import hashlib
import importlib.util
import string
import sys
from pathlib import Path

import pytest
import yaml
from hypothesis import HealthCheck, assume, example, given, settings
from hypothesis import strategies as st

from hermes_librarian.config_cleanup import remove_hybrid_age_config, remove_owned_env_values
from hermes_librarian.install_cli import merge_env_file, write_hybrid_age_block
from hermes_librarian.install_state import OWNED_ENV_KEYS

pytestmark = pytest.mark.property

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci_install_lifecycle.py"
_spec = importlib.util.spec_from_file_location("ci_install_lifecycle", SCRIPT)
lifecycle = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = lifecycle
_spec.loader.exec_module(lifecycle)

TMP = settings(max_examples=60, suppress_health_check=[HealthCheck.function_scoped_fixture],
               deadline=None)

# ---------------------------------------------------------------- strategies

segment = st.text(alphabet=string.ascii_lowercase + string.digits + "_-.", min_size=1, max_size=8).filter(
    lambda s: s not in {".", ".."})
rel_path = st.lists(segment, min_size=1, max_size=4).map("/".join)
digest = st.text(alphabet="0123456789abcdef", min_size=8, max_size=8)


@st.composite
def snapshots(draw):
    """A consistent snapshot: every parent of a path is a directory entry."""
    files = draw(st.dictionaries(rel_path, digest, max_size=12))
    snap: dict[str, str] = {}
    for path, value in files.items():
        parts = path.split("/")
        if any("/".join(parts[:i]) in files for i in range(1, len(parts))):
            continue  # a file cannot also be a directory
        for i in range(1, len(parts)):
            snap["/".join(parts[:i])] = "<dir>"
        snap[path] = value
    return snap


user_key = st.from_regex(r"[a-z][a-z_]{0,10}", fullmatch=True).filter(
    lambda k: k not in {"hybrid_age", "memory", "skills", "plugins"})
scalar = st.one_of(st.booleans(), st.integers(-1000, 1000),
                   st.text(alphabet=string.ascii_letters + " _-", max_size=12))
user_value = st.recursive(scalar, lambda children: st.one_of(
    st.lists(children, max_size=3),
    st.dictionaries(st.from_regex(r"[a-z][a-z_]{0,8}", fullmatch=True), children, max_size=3)),
    max_leaves=6)
user_config = st.dictionaries(user_key, user_value, max_size=5)
other_provider = st.sampled_from(["holographic", "honcho", "mem0", "built-in"])

env_key = st.from_regex(r"[A-Z][A-Z0-9_]{0,15}", fullmatch=True).filter(lambda k: k not in OWNED_ENV_KEYS)
env_value = st.text(alphabet=string.ascii_letters + string.digits + "-_./:", min_size=1, max_size=20)
install_updates = st.fixed_dictionaries({
    "HERMES_PG_PASSWORD": st.text(alphabet="0123456789abcdef", min_size=8, max_size=48),
    "HYBRID_AGE_DSN": st.just("postgres://hermes:pw@127.0.0.1:5452/hermes_memory_installed"),
    "HYBRID_AGE_EMBED_URL": st.just(""),
    "HYBRID_AGE_EMBED_MODEL": st.just("nomic-embed-text"),
    "HYBRID_AGE_GRAPH": st.sampled_from(["hermes_knowledge", "g2"]),
})


def fingerprints(updates: dict[str, str]) -> dict[str, str]:
    return {k: hashlib.sha256(v.encode("utf-8")).hexdigest() for k, v in updates.items()}


# ------------------------------------------------------- leftover detector

@given(snapshots())
def test_unchanged_home_has_no_findings(snap):
    assert lifecycle.home_findings(snap, dict(snap), {}, {}) == set()


@given(snapshots(), st.lists(segment, min_size=1, max_size=3), st.lists(segment, max_size=3))
def test_a_new_tree_is_reported_once_at_its_root(snap, root_parts, child_parts):
    root = "/".join(["new-" + root_parts[0], *root_parts[1:]])
    assume(not any(p == root or p.startswith(root + "/") for p in snap))
    after = dict(snap)
    parts = root.split("/")
    for i in range(1, len(parts)):
        after.setdefault("/".join(parts[:i]), "<dir>")
    after[root] = "<dir>"
    path = root
    for part in child_parts:
        path = f"{path}/{part}"
        after[path] = "<dir>"
    after[path + "/leaf"] = "abc"
    findings = lifecycle.home_findings(snap, after, {}, {})
    assert findings == {f"path:{lifecycle.top_level(set(after) - set(snap)).pop()}"}
    assert all(f.startswith("path:") for f in findings)


@given(snapshots())
def test_removed_user_files_are_findings(snap):
    assume(snap)
    victim = sorted(snap)[0]
    after = {p: v for p, v in snap.items() if p != victim and not p.startswith(victim + "/")}
    assert f"removed:{victim}" in lifecycle.home_findings(snap, after, {}, {})


@given(st.sets(st.sampled_from([f"path:{c}" for c in "abcdef"]), max_size=6),
       st.dictionaries(st.sampled_from([f"path:{c}" for c in "abcxyz"]), st.just("why"), max_size=6))
def test_classify_partitions_and_strict_known_list(findings, known):
    seen: set[str] = set()
    verdict = lifecycle.classify(findings, known, seen_known=seen)
    assert verdict.unexpected | set(verdict.known) == findings
    assert not verdict.unexpected & set(verdict.known)
    assert lifecycle.stale_known(known, seen) == {k for k in known if k not in findings}


@given(user_config)
def test_config_findings_ignore_hermes_version_stamp(cfg):
    before = yaml.safe_dump(cfg, sort_keys=False)
    after = yaml.safe_dump({**cfg, "_config_version": 33}, sort_keys=False)
    assert lifecycle.config_findings("c.yaml", before, after) == set()


@given(user_config, user_key, scalar)
def test_config_findings_name_the_changed_key(cfg, key, value):
    assume(cfg.get(key) != value)
    before = yaml.safe_dump(cfg, sort_keys=False)
    after = yaml.safe_dump({**cfg, key: value}, sort_keys=False)
    found = lifecycle.config_findings("c.yaml", before, after)
    assert found and all(f.startswith(f"config:c.yaml:{key}") for f in found)


# ------------------------------------------- install -> uninstall ownership

@TMP
@given(user_config)
def test_uninstall_keeps_every_user_key_except_the_provider(tmp_path, cfg):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    write_hybrid_age_block(path, "nomic-embed-text", "hermes_knowledge")
    remove_hybrid_age_config(path)
    after = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    assert "hybrid_age" not in after
    assert {k: v for k, v in after.items() if k != "memory"} == cfg


@TMP
@given(user_config, other_provider)
def test_uninstall_restores_the_users_memory_provider(tmp_path_factory, cfg, provider):
    from hermes_librarian import plugin_lists

    tmp_path = tmp_path_factory.mktemp("provider")
    path = tmp_path / "config.yaml"
    original = {**cfg, "memory": {"provider": provider}}
    path.write_text(yaml.safe_dump(original, sort_keys=False), encoding="utf-8")
    plugin_lists.record_preinstall_plugins(tmp_path, [path])
    write_hybrid_age_block(path, "nomic-embed-text", "hermes_knowledge")
    remove_hybrid_age_config(path, previous_provider=plugin_lists.recorded_provider(tmp_path, path))
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == original


@TMP
@given(st.dictionaries(env_key, env_value, max_size=6),
       st.lists(st.text(alphabet=string.ascii_letters + " ", max_size=20), max_size=2),
       install_updates)
def test_env_install_then_uninstall_restores_user_lines(tmp_path, user_env, comments, updates):
    path = tmp_path / ".env"
    lines = [f"# {c}" for c in comments] + [f"{k}={v}" for k, v in user_env.items()]
    original = "".join(line + "\n" for line in lines)
    path.write_text(original, encoding="utf-8")
    merge_env_file(path, updates)
    remove_owned_env_values(path, fingerprints(updates))
    assert path.read_text(encoding="utf-8").splitlines() == original.splitlines()


@TMP
@given(st.dictionaries(env_key, env_value, max_size=4), install_updates)
def test_env_keep_db_keeps_only_the_password(tmp_path, user_env, updates):
    path = tmp_path / ".env"
    path.write_text("".join(f"{k}={v}\n" for k, v in user_env.items()), encoding="utf-8")
    merge_env_file(path, updates)
    kept = {k: v for k, v in fingerprints(updates).items() if k != "HERMES_PG_PASSWORD"}
    remove_owned_env_values(path, kept)
    left = lifecycle.parse_env(path.read_text(encoding="utf-8"))
    assert left == {**user_env, "HERMES_PG_PASSWORD": updates["HERMES_PG_PASSWORD"]}


owned_user_values = st.dictionaries(
    st.sampled_from(["HYBRID_AGE_GRAPH", "HYBRID_AGE_EMBED_MODEL", "HYBRID_AGE_EMBED_URL",
                     "HERMES_LIBRARIAN_GRAPH", "HYBRID_AGE_DSN"]),
    env_value, max_size=3)


@TMP
@given(st.dictionaries(env_key, env_value, max_size=4), owned_user_values, install_updates,
       st.booleans())
def test_env_users_own_values_for_owned_keys_come_back(tmp_path, user_env, owned, updates, keep_db):
    """F6: install overwrites the user's value for a key it owns; uninstall puts it back."""
    from hermes_librarian import preinstall

    home = tmp_path / f"home-{len(list(tmp_path.iterdir()))}"
    home.mkdir()
    path = home / ".env"
    original = {**user_env, **owned}
    path.write_text("# mine\n" + "".join(f"{k}={v}\n" for k, v in original.items()), encoding="utf-8")
    preinstall.record(home, [path], OWNED_ENV_KEYS, installed_before=False, runner=None)
    merge_env_file(path, updates)
    kept = {k: v for k, v in fingerprints(updates).items()
            if not (keep_db and k == "HERMES_PG_PASSWORD")}
    remove_owned_env_values(path, kept)
    preinstall.restore_env(path, preinstall.load(home))
    text = path.read_text(encoding="utf-8")
    expected = dict(original)
    if keep_db:
        expected.setdefault("HERMES_PG_PASSWORD", updates["HERMES_PG_PASSWORD"])
    assert lifecycle.parse_env(text) == expected
    assert "# mine" in text


def test_preinstall_is_not_recorded_over_an_earlier_install(tmp_path):
    from hermes_librarian import preinstall

    (tmp_path / ".env").write_text("HYBRID_AGE_GRAPH=ours\n", encoding="utf-8")
    preinstall.record(tmp_path, [tmp_path / ".env"], OWNED_ENV_KEYS, installed_before=True, runner=None)
    assert preinstall.load(tmp_path) is None


@given(st.lists(st.sampled_from(["a*", "b?", "c", "path:x*"]), min_size=1, max_size=4),
       st.sampled_from(["a1", "b2", "c", "path:xy", "zz"]))
def test_alternatives_match_like_any_single_pattern(alternatives, finding):
    import fnmatch
    expected = any(fnmatch.fnmatch(finding, alt) for alt in alternatives)
    assert lifecycle.matches(finding, "|".join(alternatives)) is expected


@given(st.dictionaries(st.sampled_from(["k1", "k2", "k3"]), st.just("why"), min_size=1))
def test_entries_that_need_verify_are_never_stale_without_it(known):
    skip = frozenset(known)
    assert lifecycle.stale_known(known, set(), skip=skip) == set()


@given(user_config, st.dictionaries(user_key, user_value, max_size=3), st.sets(user_key, max_size=2),
       st.one_of(st.none(), other_provider), other_provider)
# Found by CI on PR 212: PyYAML quotes YAML 1.1 boolean words used as keys ('on': []),
# and the top-level block finder only matched bare keys, so dropping one failed.
@example(cfg={"a": False, "on": []}, changes={}, dropped={"on"}, old_provider=None,
         provider="holographic")
def test_reapply_keeps_comments_and_reaches_the_rewritten_config(cfg, changes, dropped, old_provider, provider):
    """F7: after a full rewrite (Hermes ``memory setup``), the user's comment survives
    and the file still parses to exactly what the rewrite wrote."""
    from hermes_librarian.yaml_text import reapply_onto

    original_doc = dict(cfg)
    if old_provider is not None:
        original_doc["memory"] = {"provider": old_provider}
    original = "# the user's own comment\n" + (
        yaml.safe_dump(original_doc, sort_keys=False) if original_doc else "")
    new_doc = {k: v for k, v in {**original_doc, **changes}.items() if k not in dropped}
    new_doc["memory"] = {"provider": provider}
    new_doc["_config_version"] = 33
    rewritten = "# template\n" + yaml.safe_dump(new_doc, sort_keys=False)
    kept = reapply_onto(original, rewritten)
    assert kept is not None
    assert yaml.safe_load(kept) == new_doc
    assert kept.startswith("# the user's own comment\n")
