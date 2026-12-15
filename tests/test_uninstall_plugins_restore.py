"""Uninstall restores plugins.enabled / plugins.disabled and removes install leftovers."""

import json
import subprocess
import sys
import types
from dataclasses import replace

import pytest
import yaml

from hermes_memory import plugin_lists
from hermes_memory.install_state import InstallState, install_state_path, write_install_state
from hermes_memory.uninstall_cli import main

PRE_INSTALL = """\
# Hermes Agent CLI Configuration
plugins:
  clone_timeout_seconds: 300
  enabled:
    - google
    - qqbot
  disabled: []
memory:
  provider: built-in
"""

INSTALLED = """\
plugins:
  enabled:
  - hybrid-age
  disabled:
  - pgvector
memory:
  provider: hybrid-age
hybrid_age:
  graph: hermes_knowledge
"""


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setitem(sys.modules, "hermes_memory.graph_api", types.SimpleNamespace(stop_daemon=lambda: None))

    def runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, "", "")

    return runner


def make_state(home, **kw):
    base = InstallState(
        sha="a" * 40, ref="v1.7.1", compose_project="hermes-memory-installed",
        compose_container="hermes-memory-postgres-installed",
        compose_file=str(home / "compose" / "hermes-memory-installed.yml"),
        database_host="127.0.0.1", database_port=5452,
        database_name="hermes_memory_installed", database_user="hermes",
        plugin_dirs=(), skill_dirs=(), config_paths=(str(home / "config.yaml"),), env_paths=(),
        owned_env_fingerprints={}, status="complete",
    )
    return replace(base, **kw)


def plugins_of(path):
    return yaml.safe_load(path.read_text()).get("plugins") or {}


def test_snapshot_round_trip_restores_preinstall_lists(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(PRE_INSTALL)
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,))
    cfg.write_text(INSTALLED)
    assert plugin_lists.restore_plugins(tmp_path, (cfg,)) is True
    assert plugins_of(cfg)["enabled"] == ["google", "qqbot"]
    assert plugins_of(cfg)["disabled"] == []
    assert not plugin_lists.snapshot_path(tmp_path).exists()


def test_snapshot_is_kept_from_first_install_on_reinstall(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(PRE_INSTALL)
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,))
    cfg.write_text(INSTALLED)
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,))  # reinstall while installed
    plugin_lists.restore_plugins(tmp_path, (cfg,))
    assert plugins_of(cfg)["enabled"] == ["google", "qqbot"]


def test_snapshot_records_absent_keys_and_restores_absence(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("memory:\n  provider: built-in\n")
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,))
    cfg.write_text(INSTALLED)
    plugin_lists.restore_plugins(tmp_path, (cfg,))
    loaded = yaml.safe_load(cfg.read_text())
    assert "enabled" not in (loaded.get("plugins") or {})
    assert "disabled" not in (loaded.get("plugins") or {})


def test_snapshot_holds_no_other_config_values(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(PRE_INSTALL + "secret_like: value-should-not-be-copied\n")
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,))
    text = plugin_lists.snapshot_path(tmp_path).read_text()
    assert "value-should-not-be-copied" not in text
    assert set(json.loads(text)) == {"version", "configs"}


def test_fallback_without_snapshot_removes_only_our_entries(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("plugins:\n  enabled:\n  - google\n  - hybrid-age\n  disabled:\n  - pgvector\n  - other\n")
    assert plugin_lists.restore_plugins(tmp_path, (cfg,)) is False
    assert plugins_of(cfg)["enabled"] == ["google"]
    assert plugins_of(cfg)["disabled"] == ["other"]


def test_fallback_restores_recorded_hermes_defaults_when_list_would_be_empty(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("plugins:\n  enabled:\n  - hybrid-age\n  disabled:\n  - pgvector\n_default_plugins_installed:\n- google\n- weixin\n")
    plugin_lists.restore_plugins(tmp_path, (cfg,))
    assert plugins_of(cfg)["enabled"] == ["google", "weixin"]
    assert "disabled" not in plugins_of(cfg)


def test_fallback_drops_enabled_key_when_nothing_known(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("plugins:\n  enabled:\n  - hybrid-age\n  disabled:\n  - pgvector\n")
    plugin_lists.restore_plugins(tmp_path, (cfg,))
    assert "enabled" not in plugins_of(cfg)


def test_uninstall_keep_db_restores_plugins(tmp_path, calls):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(PRE_INSTALL)
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,))
    cfg.write_text(INSTALLED)
    write_install_state(install_state_path(tmp_path), make_state(tmp_path))
    assert main(["--force", "--keep-db"], home=tmp_path, runner=calls) == 0
    assert plugins_of(cfg)["enabled"] == ["google", "qqbot"]
    assert plugins_of(cfg)["disabled"] == []
    assert "hybrid_age" not in yaml.safe_load(cfg.read_text())


def _leftovers(home):
    compose = home / "compose" / "hermes-memory-installed.yml"
    compose.parent.mkdir(parents=True)
    compose.write_text("services: {}\n")
    (home / "hermes-memory").mkdir()
    return compose


def test_full_uninstall_removes_compose_record_and_empty_install_dir(tmp_path, calls):
    compose = _leftovers(tmp_path)
    write_install_state(install_state_path(tmp_path), make_state(tmp_path))
    assert main(["--force"], home=tmp_path, runner=calls) == 0
    assert not compose.exists()
    assert not compose.parent.exists()
    assert not (tmp_path / "hermes-memory").exists()


def test_keep_db_uninstall_keeps_compose_record(tmp_path, calls):
    compose = _leftovers(tmp_path)
    write_install_state(install_state_path(tmp_path), make_state(tmp_path))
    assert main(["--force", "--keep-db"], home=tmp_path, runner=calls) == 0
    assert compose.exists()
    assert not (tmp_path / "hermes-memory").exists()


def test_full_uninstall_keeps_nonempty_install_dir_and_foreign_compose_files(tmp_path, calls):
    compose = _leftovers(tmp_path)
    (compose.parent / "other.yml").write_text("x\n")
    (tmp_path / "hermes-memory" / "notes.txt").write_text("keep\n")
    write_install_state(install_state_path(tmp_path), make_state(tmp_path))
    assert main(["--force"], home=tmp_path, runner=calls) == 0
    assert not compose.exists()
    assert (compose.parent / "other.yml").exists()
    assert (tmp_path / "hermes-memory" / "notes.txt").exists()


def test_full_uninstall_without_record_still_removes_own_compose_record(tmp_path, calls):
    compose = _leftovers(tmp_path)
    assert main(["--force", "--keep-db"], home=tmp_path, runner=calls) == 0
    assert compose.exists()


def test_upgrade_from_install_without_snapshot_uses_fallback(tmp_path, calls):
    # An older version installed first: its record exists, no snapshot, lists already replaced.
    cfg = tmp_path / "config.yaml"
    cfg.write_text("plugins:\n  enabled:\n  - my-plugin\nmemory:\n  provider: hybrid-age\n")
    write_install_state(install_state_path(tmp_path), make_state(tmp_path))
    cfg.write_text("plugins:\n  enabled:\n  - hybrid-age\n  disabled:\n  - pgvector\nmemory:\n  provider: hybrid-age\n")
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,), installed_before=True)
    assert not plugin_lists.snapshot_path(tmp_path).exists()
    assert main(["--force"], home=tmp_path, runner=calls) == 0
    assert "hybrid-age" not in plugins_of(cfg).get("enabled", [])
    assert "pgvector" not in plugins_of(cfg).get("disabled", [])


def test_fallback_handles_lists_stored_as_strings_by_older_hermes(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("plugins:\n  enabled: \"['hybrid-age']\"\n  disabled: \"['pgvector']\"\n")
    plugin_lists.restore_plugins(tmp_path, (cfg,))
    assert "enabled" not in plugins_of(cfg)
    assert "disabled" not in plugins_of(cfg)


def test_fallback_drops_an_emptied_plugins_mapping(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("plugins:\n  enabled:\n  - hybrid-age\n  disabled:\n  - pgvector\nmemory:\n  provider: built-in\n")
    plugin_lists.restore_plugins(tmp_path, (cfg,))
    assert "plugins" not in yaml.safe_load(cfg.read_text())


@pytest.mark.parametrize("link", ["profiles", "profiles/librarian"])
def test_restore_does_not_follow_symlinked_parent_folders(tmp_path, link):
    home = tmp_path / "home"
    outside = tmp_path / "outside"
    home.mkdir()
    outside.mkdir()
    target = outside / "config.yaml"
    target.write_text("plugins:\n  enabled:\n  - hybrid-age\n  disabled:\n  - pgvector\n")
    before = target.read_text()
    if link == "profiles":
        (outside / "librarian").mkdir()
        (outside / "librarian" / "config.yaml").write_text(before)
        (home / "profiles").symlink_to(outside, target_is_directory=True)
        victim = outside / "librarian" / "config.yaml"
    else:
        (home / "profiles").mkdir()
        (home / "profiles" / "librarian").symlink_to(outside, target_is_directory=True)
        victim = target
    cfg = home / "profiles" / "librarian" / "config.yaml"
    plugin_lists.record_preinstall_plugins(home, (cfg,))
    with pytest.raises(ValueError):
        plugin_lists.restore_plugins(home, (cfg,))
    assert victim.read_text() == before


@pytest.mark.parametrize("link", ["profiles", "profiles/librarian"])
def test_uninstall_reports_incomplete_for_symlinked_profile_parent(tmp_path, calls, link):
    home = tmp_path / "home"
    outside = tmp_path / "outside"
    home.mkdir()
    outside.mkdir()
    before = "plugins:\n  enabled:\n  - hybrid-age\n  disabled:\n  - pgvector\n"
    if link == "profiles":
        (outside / "librarian").mkdir()
        victim = outside / "librarian" / "config.yaml"
        victim.write_text(before)
        (home / "profiles").symlink_to(outside, target_is_directory=True)
    else:
        victim = outside / "config.yaml"
        victim.write_text(before)
        (home / "profiles").mkdir()
        (home / "profiles" / "librarian").symlink_to(outside, target_is_directory=True)
    write_install_state(install_state_path(home), make_state(home, config_paths=()))
    assert main(["--force", "--keep-db"], home=home, runner=calls) != 0
    assert victim.read_text() == before


def test_uninstall_restores_the_previous_memory_provider(tmp_path, calls, capsys):
    """F1: the provider in use before install comes back, not built-in."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(PRE_INSTALL.replace("provider: built-in", "provider: honcho"))
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,))
    cfg.write_text(INSTALLED)
    write_install_state(install_state_path(tmp_path), make_state(tmp_path))
    assert main(["--force", "--keep-db"], home=tmp_path, runner=calls) == 0
    assert yaml.safe_load(cfg.read_text())["memory"]["provider"] == "honcho"
    assert "Restored memory.provider" in capsys.readouterr().out


def test_uninstall_says_when_it_falls_back_to_built_in(tmp_path, calls, capsys):
    """No saved provider (installed by v1.7.2 or earlier): built-in, and the user is told."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(INSTALLED)
    write_install_state(install_state_path(tmp_path), make_state(tmp_path))
    assert main(["--force", "--keep-db"], home=tmp_path, runner=calls) == 0
    assert yaml.safe_load(cfg.read_text())["memory"]["provider"] == "built-in"
    assert "was not recorded" in capsys.readouterr().out


def test_snapshot_records_the_provider_name_only(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(PRE_INSTALL.replace("provider: built-in", "provider: mem0\n  api_key_env: X"))
    plugin_lists.record_preinstall_plugins(tmp_path, (cfg,))
    entry = json.loads(plugin_lists.snapshot_path(tmp_path).read_text())["configs"][str(cfg)]
    assert entry["memory_provider"] == {"memory": True, "provider": "mem0"}
    assert "api_key_env" not in plugin_lists.snapshot_path(tmp_path).read_text()
