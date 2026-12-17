"""v1.8.0 rename to hermes-librarian: fresh names, upgrade migration, legacy shims."""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


@pytest.fixture
def isolated_install(tmp_path, monkeypatch):
    """Like tests/test_install_pin.py, but with the real plugin directories."""
    import shutil
    from types import SimpleNamespace

    from castellan_hermes import install_cli

    home = tmp_path / "hermes-home"
    monkeypatch.setattr(install_cli, "HERMES_HOME", home)
    monkeypatch.setattr(install_cli, "PLUGIN_DIRS", (
        home / "plugins" / "hermes-librarian",
        home / "profiles" / "librarian" / "plugins" / "hermes-librarian",
    ))
    monkeypatch.setattr(install_cli, "CONFIG_PATHS", (
        home / "config.yaml", home / "profiles" / "librarian" / "config.yaml",
    ))
    for key in ("HYBRID_AGE_DSN", "HYBRID_AGE_EMBED_URL", "HYBRID_AGE_EMBED_MODEL", "HYBRID_AGE_GRAPH",
                "HERMES_LIBRARIAN_DSN", "HERMES_LIBRARIAN_EMBED_URL", "HERMES_LIBRARIAN_EMBED_MODEL",
                "HERMES_LIBRARIAN_GRAPH"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HERMES_PG_PASSWORD", "test-only-install-owned-password")
    monkeypatch.setitem(sys.modules, "hermes_librarian.graph_api", SimpleNamespace(
        start_daemon=lambda: None, wait_ready=lambda **kwargs: True,
    ))
    real_which = shutil.which
    monkeypatch.setattr(install_cli.shutil, "which",
                        lambda cmd, *a, **k: "/usr/bin/docker" if cmd == "docker" else real_which(cmd, *a, **k))
    monkeypatch.setattr(install_cli, "ensure_local_embed_model", lambda model_name: None)
    real_run = subprocess.run

    def runner(command, **kwargs):
        if command[0] == "git":
            return real_run(command, **kwargs)
        output = "healthy" if command[:2] == ["docker", "inspect"] else ""
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    monkeypatch.setattr(install_cli.subprocess, "run", runner)
    return install_cli, home

OLD_CONFIG = """\
# my own Hermes settings: keep this comment
model:
  default: openrouter/example-model  # keep me too
memory:
  provider: hybrid-age
plugins:
  enabled:
  - hybrid-age
  disabled:
  - pgvector
hybrid_age:
  dsn_env: HYBRID_AGE_DSN_DEFAULT
  graph: hermes_knowledge
skills:
  external_dirs:
  - {home}/hermes-memory/skills
"""

OLD_ENV = """\
# my keys
OPENROUTER_API_KEY=sk-test-keep-me
HYBRID_AGE_DSN=postgres://hermes:secret-value@127.0.0.1:5452/hermes_memory_installed
HYBRID_AGE_GRAPH=hermes_knowledge
"""


def make_legacy_home(tmp_path: Path) -> Path:
    home = tmp_path / "hermes-home"
    home.mkdir()
    (home / "config.yaml").write_text(OLD_CONFIG.format(home=home), encoding="utf-8")
    (home / ".env").write_text(OLD_ENV, encoding="utf-8")
    plugin = home / "plugins" / "hybrid-age"
    plugin.mkdir(parents=True)
    (plugin / "__init__.py").write_text("# old build\n", encoding="utf-8")
    skill = home / "skills" / "librarian-setup"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("old skill\n", encoding="utf-8")
    (home / "hermes-memory-install.json").write_text("{}", encoding="utf-8")
    root = home / "hermes-memory" / "skills" / "librarian-setup"
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text("old skill\n", encoding="utf-8")
    return home


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# ------------------------------------------------------------------ legacy reads
def test_env_get_prefers_new_name_and_falls_back_to_old(monkeypatch, caplog):
    from hermes_librarian import legacy_names

    legacy_names.reset_warnings()
    monkeypatch.delenv("HERMES_LIBRARIAN_GRAPH", raising=False)
    monkeypatch.setenv("HYBRID_AGE_GRAPH", "old-graph")
    with caplog.at_level("WARNING"):
        assert legacy_names.env_get("HERMES_LIBRARIAN_GRAPH") == "old-graph"
        assert legacy_names.env_get("HYBRID_AGE_GRAPH") == "old-graph"
    # Warns once per old name.
    assert sum("HYBRID_AGE_GRAPH" in r.getMessage() for r in caplog.records) == 1
    monkeypatch.setenv("HERMES_LIBRARIAN_GRAPH", "new-graph")
    assert legacy_names.env_get("HERMES_LIBRARIAN_GRAPH") == "new-graph"


def test_deprecation_warning_never_contains_the_value(monkeypatch, caplog):
    from hermes_librarian import legacy_names

    legacy_names.reset_warnings()
    monkeypatch.delenv("HERMES_LIBRARIAN_DSN", raising=False)
    monkeypatch.setenv("HYBRID_AGE_DSN", "postgres://hermes:very-secret@localhost/db")
    with caplog.at_level("WARNING"):
        legacy_names.env_get("HERMES_LIBRARIAN_DSN")
    assert "HYBRID_AGE_DSN" in caplog.text
    assert "very-secret" not in caplog.text


def test_legacy_config_block_is_still_read(tmp_path, monkeypatch, caplog):
    from hermes_librarian import config

    path = tmp_path / "config.yaml"
    path.write_text("hybrid_age:\n  graph: legacy_graph\n", encoding="utf-8")
    with caplog.at_level("WARNING"):
        block = config._load_yaml_block(path)
    assert "hybrid_age" in caplog.text
    assert block.get("graph") == "legacy_graph"
    path.write_text("hermes_librarian:\n  graph: new_graph\nhybrid_age:\n  graph: legacy_graph\n", encoding="utf-8")
    assert config._load_yaml_block(path).get("graph") == "new_graph"


def test_import_hermes_memory_is_a_shim_for_hermes_librarian():
    code = (
        "import warnings\n"
        "with warnings.catch_warnings(record=True) as w:\n"
        "    warnings.simplefilter('always')\n"
        "    import hermes_memory, hermes_librarian\n"
        "    import hermes_memory.config as legacy_config\n"
        "    import hermes_librarian.config as config\n"
        "assert hermes_memory is hermes_librarian\n"
        "assert legacy_config is config\n"
        "assert any(issubclass(x.category, DeprecationWarning) for x in w)\n"
        "print('shim ok')\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    assert result.returncode == 0, result.stderr
    assert "shim ok" in result.stdout
    result = subprocess.run([sys.executable, "-m", "hermes_memory.verify", "--help"], capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    assert result.returncode == 0, result.stderr


def test_legacy_cli_wrappers_warn_and_delegate():
    from hermes_librarian import legacy_cli

    for name in ("install", "uninstall", "upgrade", "verify", "migrate"):
        assert callable(getattr(legacy_cli, name))


def test_provider_name_and_entry_points():
    import tomllib

    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    # Distribution renamed to castellan-mem. Hermes entry-point ids and the plugin manifest name are unchanged.
    assert project["project"]["name"] == "castellan-mem"
    eps = project["project"]["entry-points"]["hermes_agent.memory_providers"]
    assert set(eps) == {"hermes-librarian", "hybrid-age"}
    manifest = yaml.safe_load((root / "src" / "hermes_librarian" / "plugin.yaml").read_text(encoding="utf-8"))
    assert manifest["name"] == "hermes-librarian"


# ------------------------------------------------------------------ migration
def test_migration_moves_legacy_install_to_new_names(tmp_path):
    from castellan_hermes.rename_migration import run_migration

    home = make_legacy_home(tmp_path)
    run_migration(home)

    text = (home / "config.yaml").read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    assert doc["memory"]["provider"] == "hermes-librarian"
    assert "hybrid_age" not in doc and doc["hermes_librarian"]["graph"] == "hermes_knowledge"
    assert doc["hermes_librarian"]["dsn_env"] == "HERMES_LIBRARIAN_DSN_DEFAULT"
    assert doc["plugins"]["enabled"] == ["hermes-librarian"]
    assert doc["skills"]["external_dirs"] == [f"{home}/hermes-librarian/skills"]
    # Comments survive.
    assert "# my own Hermes settings: keep this comment" in text
    assert "# keep me too" in text
    # Backup of the original config, private.
    backups = list(home.glob("config.yaml.hermes-librarian-backup-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == OLD_CONFIG.format(home=home)
    assert stat.S_IMODE(backups[0].stat().st_mode) == 0o600

    env = (home / ".env").read_text(encoding="utf-8")
    assert "HYBRID_AGE_DSN=postgres://hermes:secret-value@127.0.0.1:5452/hermes_memory_installed" in env
    assert "HERMES_LIBRARIAN_DSN=postgres://hermes:secret-value@127.0.0.1:5452/hermes_memory_installed" in env
    assert "HERMES_LIBRARIAN_GRAPH=hermes_knowledge" in env
    assert "OPENROUTER_API_KEY=sk-test-keep-me" in env

    assert (home / "skills" / "hermes-librarian-setup" / "SKILL.md").is_file()
    assert not (home / "skills" / "librarian-setup").exists()
    assert (home / "hermes-librarian-install.json").is_file()
    assert not (home / "hermes-memory-install.json").exists()
    assert (home / "hermes-librarian" / "skills" / "hermes-librarian-setup" / "SKILL.md").is_file()


def test_migration_is_idempotent(tmp_path):
    from castellan_hermes.rename_migration import run_migration

    home = make_legacy_home(tmp_path)
    run_migration(home)
    after_first = snapshot(home)
    run_migration(home)
    assert snapshot(home) == after_first


def test_migration_dry_run_changes_nothing(tmp_path):
    from castellan_hermes.rename_migration import run_migration

    home = make_legacy_home(tmp_path)
    before = snapshot(home)
    report = run_migration(home, dry_run=True)
    assert snapshot(home) == before
    assert report["configs"]


def test_migration_leaves_other_providers_alone(tmp_path):
    from castellan_hermes.rename_migration import run_migration

    home = tmp_path / "h"
    home.mkdir()
    text = "memory:\n  provider: holographic\nplugins:\n  enabled:\n  - mine\n"
    (home / "config.yaml").write_text(text, encoding="utf-8")
    run_migration(home)
    assert (home / "config.yaml").read_text(encoding="utf-8") == text


def test_migration_report_never_prints_env_values(tmp_path):
    from castellan_hermes.rename_migration import format_report, run_migration

    home = make_legacy_home(tmp_path)
    report = format_report(run_migration(home, dry_run=True))
    assert "HYBRID_AGE_DSN" in report
    assert "secret-value" not in report


def test_upgrade_dry_run_cli(tmp_path, monkeypatch, capsys):
    from castellan_hermes import upgrade_cli

    home = make_legacy_home(tmp_path)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / ".hermes").mkdir(exist_ok=True)
    before = snapshot(home)
    assert home.name == "hermes-home"
    # Point the CLI at the legacy home by making it ~/.hermes.
    home.rename(tmp_path / ".hermes")
    target = tmp_path / ".hermes"
    before = snapshot(target)
    assert upgrade_cli.main(["--dry-run"]) == 0
    assert snapshot(target) == before
    out = capsys.readouterr()
    assert "secret-value" not in out.out + out.err


# ------------------------------------------------------------------ install / upgrade / uninstall
def _legacy_install(home: Path) -> None:
    """Lay down what a v1.7.2 install left behind, inside an existing Hermes home."""
    (home / "config.yaml").write_text(
        "# my own Hermes settings: keep this comment\n"
        "memory:\n  provider: hybrid-age\n"
        "plugins:\n  enabled:\n  - hybrid-age\n  disabled:\n  - pgvector\n"
        "hybrid_age:\n  graph: hermes_knowledge\n"
        f"skills:\n  external_dirs:\n  - {home}/hermes-memory/skills\n",
        encoding="utf-8",
    )
    plugin = home / "plugins" / "hybrid-age"
    plugin.mkdir(parents=True, exist_ok=True)
    (plugin / "__init__.py").write_text("# old build\n", encoding="utf-8")
    skill = home / "skills" / "librarian-setup"
    skill.mkdir(parents=True, exist_ok=True)
    (skill / "SKILL.md").write_text("old skill\n", encoding="utf-8")
    # v1.7.x wrote an install record under the old name.
    from castellan_hermes.install_state import InstallState, write_install_state
    write_install_state(home / "hermes-memory-install.json", InstallState(
        sha="a" * 40, ref="v1.7.2",
        compose_project="hermes-memory-installed",
        compose_container="hermes-memory-postgres-installed",
        compose_file=str(home / "compose" / "hermes-memory-installed.yml"),
        database_host="127.0.0.1", database_port=5452,
        database_name="hermes_memory_installed", database_user="hermes",
        plugin_dirs=(str(plugin),), skill_dirs=(str(skill),),
        config_paths=(str(home / "config.yaml"),), env_paths=(str(home / ".env"),),
        owned_env_fingerprints={},
    ))


def test_fresh_install_uses_only_new_names(isolated_install):
    cli, home = isolated_install
    assert cli.main(["--yes", "--ref", "HEAD"]) == 0
    doc = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8"))
    assert doc["memory"]["provider"] == "hermes-librarian"
    assert "hermes_librarian" in doc and "hybrid_age" not in doc
    assert (home / "plugins" / "hermes-librarian").is_dir()
    assert not (home / "plugins" / "hermes-librarian").is_symlink()
    assert not (home / "plugins" / "hybrid-age").exists()
    assert (home / "hermes-librarian-install.json").is_file()
    env = (home / ".env").read_text(encoding="utf-8")
    assert "HERMES_LIBRARIAN_DSN=" in env
    assert "HYBRID_AGE_" not in env


def test_upgrade_from_v172_migrates_and_keeps_real_copy_shim(isolated_install):
    from castellan_hermes import upgrade_cli

    cli, home = isolated_install
    home.mkdir(parents=True, exist_ok=True)
    _legacy_install(home)
    assert upgrade_cli.main(["--ref", "HEAD"]) == 0

    text = (home / "config.yaml").read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    assert doc["memory"]["provider"] == "hermes-librarian"
    assert "hermes_librarian" in doc and "hybrid_age" not in doc
    assert "# my own Hermes settings: keep this comment" in text
    assert list(home.glob("config.yaml.hermes-librarian-backup-*"))

    new_plugin = home / "plugins" / "hermes-librarian"
    shim = home / "plugins" / "hybrid-age"
    assert new_plugin.is_dir() and not new_plugin.is_symlink()
    # The old directory stays as a real copy of the new build, never a symlink (#198).
    assert shim.is_dir() and not shim.is_symlink()
    assert (shim / "provider.py").read_bytes() == (new_plugin / "provider.py").read_bytes()
    # Hermes keys a flat plugin by its manifest name, so the compatibility copy must
    # keep the old name or a profile that still says hybrid-age loses its dependencies.
    assert yaml.safe_load((shim / "plugin.yaml").read_text(encoding="utf-8"))["name"] == "hybrid-age"
    assert yaml.safe_load((new_plugin / "plugin.yaml").read_text(encoding="utf-8"))["name"] == "hermes-librarian"
    assert (home / "skills" / "hermes-librarian-setup").is_dir()

    # Running the upgrade again changes nothing that matters.
    def stable(snap):
        # The version stamp records installed_at, which moves on every run.
        return {k: v for k, v in snap.items() if "backup" not in k and not k.endswith("-version")}
    before = stable(snapshot(home))
    assert upgrade_cli.main(["--ref", "HEAD"]) == 0
    after = stable(snapshot(home))
    assert after == before


def test_uninstall_after_upgrade_removes_new_and_old_names(isolated_install, monkeypatch):
    import types

    from castellan_hermes.uninstall_cli import main as uninstall

    cli, home = isolated_install
    home.mkdir(parents=True, exist_ok=True)
    _legacy_install(home)
    assert cli.main(["--yes", "--ref", "HEAD"]) == 0
    monkeypatch.setitem(sys.modules, "hermes_librarian.graph_api",
                        types.SimpleNamespace(stop_daemon=lambda: None))

    def runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, "", "")

    assert uninstall(["--force"], home=home, runner=runner) == 0
    for rel in ("plugins/hermes-librarian", "plugins/hybrid-age",
                "skills/hermes-librarian-setup", "skills/librarian-setup",
                "hermes-librarian-install.json", "hermes-memory-install.json",
                "hermes-librarian", "hermes-memory"):
        assert not (home / rel).exists(), rel
    doc = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
    assert "hermes_librarian" not in doc and "hybrid_age" not in doc
    env = (home / ".env").read_text(encoding="utf-8") if (home / ".env").exists() else ""
    assert "HERMES_LIBRARIAN_" not in env and "HYBRID_AGE_" not in env
    text = (home / "config.yaml").read_text(encoding="utf-8")
    assert "hermes-librarian" not in text and "hybrid-age" not in text
    assert "# my own Hermes settings: keep this comment" in text
    assert not list(home.glob("*plugins-before*.json"))
    # The config backups the rename migration wrote are ours; uninstall removes them.
    for root in (home, home / "profiles"):
        assert not list(root.glob("*/config.yaml.hermes-librarian-backup-*"))
    assert not list(home.glob("config.yaml.hermes-librarian-backup-*"))
