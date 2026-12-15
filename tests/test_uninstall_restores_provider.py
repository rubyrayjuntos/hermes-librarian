"""F1: uninstall restores the memory.provider the user had before the first install."""

import json
import subprocess
import sys
import types

import pytest
import yaml

from hermes_librarian import plugin_lists
from hermes_librarian.config_cleanup import remove_hybrid_age_config
from hermes_librarian.install_cli import write_hybrid_age_block


def _home(tmp_path, provider_line):
    home = tmp_path / "hermes-home"
    home.mkdir()
    (home / "config.yaml").write_text(
        "# my settings\nmemory:\n" + provider_line + "  memory_enabled: true\n",
        encoding="utf-8",
    )
    return home


def _install_like(home):
    write_hybrid_age_block(home / "config.yaml", "nomic-embed-text", "hermes_knowledge")


def _provider(home):
    doc = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
    return (doc.get("memory") or {}).get("provider", "<absent>")


@pytest.mark.parametrize("before", ["honcho", "holographic", "built-in"])
def test_uninstall_restores_recorded_provider(tmp_path, before):
    home = _home(tmp_path, f"  provider: {before}\n")
    plugin_lists.record_preinstall_plugins(home, [home / "config.yaml"])
    _install_like(home)
    assert _provider(home) == "hermes-librarian"
    remove_hybrid_age_config(home / "config.yaml",
                             previous_provider=plugin_lists.recorded_provider(home, home / "config.yaml"))
    assert _provider(home) == before
    assert "# my settings" in (home / "config.yaml").read_text(encoding="utf-8")


def test_uninstall_removes_provider_key_that_was_absent(tmp_path):
    home = _home(tmp_path, "")
    plugin_lists.record_preinstall_plugins(home, [home / "config.yaml"])
    _install_like(home)
    remove_hybrid_age_config(home / "config.yaml",
                             previous_provider=plugin_lists.recorded_provider(home, home / "config.yaml"))
    assert _provider(home) == "<absent>"


def test_uninstall_keeps_a_provider_the_user_changed_after_install(tmp_path):
    home = _home(tmp_path, "  provider: honcho\n")
    plugin_lists.record_preinstall_plugins(home, [home / "config.yaml"])
    _install_like(home)
    path = home / "config.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("provider: hermes-librarian", "provider: mem0"),
                    encoding="utf-8")
    remove_hybrid_age_config(path, previous_provider=plugin_lists.recorded_provider(home, path))
    assert _provider(home) == "mem0"


def test_old_snapshot_without_provider_falls_back_to_built_in(tmp_path):
    home = _home(tmp_path, "  provider: honcho\n")
    (home / plugin_lists.SNAPSHOT_NAME).write_text(json.dumps(
        {"version": 1, "configs": {str(home / "config.yaml"): {"enabled": [], "disabled": []}}}),
        encoding="utf-8")
    _install_like(home)
    assert plugin_lists.recorded_provider(home, home / "config.yaml") is plugin_lists.NOT_RECORDED
    remove_hybrid_age_config(home / "config.yaml",
                             previous_provider=plugin_lists.recorded_provider(home, home / "config.yaml"))
    assert _provider(home) == "built-in"


def test_reinstall_keeps_the_first_recorded_provider(tmp_path):
    home = _home(tmp_path, "  provider: honcho\n")
    plugin_lists.record_preinstall_plugins(home, [home / "config.yaml"])
    _install_like(home)
    plugin_lists.record_preinstall_plugins(home, [home / "config.yaml"], installed_before=True)
    assert plugin_lists.recorded_provider(home, home / "config.yaml") == "honcho"


def test_recorded_own_provider_is_not_restored(tmp_path):
    home = _home(tmp_path, "  provider: hybrid-age\n")
    plugin_lists.record_preinstall_plugins(home, [home / "config.yaml"])
    _install_like(home)
    remove_hybrid_age_config(home / "config.yaml",
                             previous_provider=plugin_lists.recorded_provider(home, home / "config.yaml"))
    assert _provider(home) == "built-in"


def test_full_install_then_uninstall_restores_provider(tmp_path, monkeypatch):
    from hermes_librarian import install_cli
    from hermes_librarian.uninstall_cli import main as uninstall

    home = tmp_path / "hermes-home"
    home.mkdir()
    (home / "config.yaml").write_text("memory:\n  provider: honcho\n", encoding="utf-8")
    profile = home / "profiles" / "librarian"
    profile.mkdir(parents=True)
    (profile / "config.yaml").write_text("memory:\n  provider: holographic\n", encoding="utf-8")
    monkeypatch.setattr(install_cli, "HERMES_HOME", home)
    monkeypatch.setattr(install_cli, "PLUGIN_DIRS", (
        home / "plugins" / "hermes-librarian", profile / "plugins" / "hermes-librarian"))
    monkeypatch.setattr(install_cli, "CONFIG_PATHS", (home / "config.yaml", profile / "config.yaml"))
    for key in ("HYBRID_AGE_DSN", "HERMES_LIBRARIAN_DSN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HERMES_PG_PASSWORD", "test-only-install-owned-password")
    monkeypatch.setitem(sys.modules, "hermes_librarian.graph_api", types.SimpleNamespace(
        start_daemon=lambda: None, wait_ready=lambda **kwargs: True, stop_daemon=lambda: None))
    monkeypatch.setattr(install_cli, "ensure_local_embed_model", lambda model_name: None)
    real_run = subprocess.run

    def runner(command, **kwargs):
        if command[0] == "git":
            return real_run(command, **kwargs)
        output = "healthy" if command[:2] == ["docker", "inspect"] else ""
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    monkeypatch.setattr(install_cli.subprocess, "run", runner)
    assert install_cli.main(["--yes", "--ref", "HEAD"]) == 0
    assert _provider(home) == "hermes-librarian"

    def uninstall_runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, "", "")

    assert uninstall(["--force"], home=home, runner=uninstall_runner) == 0
    assert _provider(home) == "honcho"
    doc = yaml.safe_load((profile / "config.yaml").read_text(encoding="utf-8")) or {}
    assert (doc.get("memory") or {}).get("provider") == "holographic"
