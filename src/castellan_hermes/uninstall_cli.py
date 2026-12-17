#!/usr/bin/env python3
"""hermes-memory-uninstall — Uninstall CLI for Hermes Librarian."""

import argparse
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from psycopg import Error as PsycopgError
from psycopg.conninfo import conninfo_to_dict

from castellan_hermes.config_cleanup import remove_hybrid_age_config, remove_owned_env_values
from castellan_hermes.install_state import InstallState, install_state_path, load_install_state

HERMES_HOME = Path.home() / ".hermes"


@dataclass(frozen=True)
class UninstallTarget:
    host: str
    port: int
    database: str
    user: str
    password: str | None = None


def resolve_uninstall_target(args: argparse.Namespace, state: InstallState | None) -> UninstallTarget | None:
    """Resolve an explicit or recorded target without guessing a database."""
    if args.dsn is not None:
        try:
            parts = conninfo_to_dict(args.dsn)
            if set(parts) - {"host", "port", "dbname", "user", "password"}:
                raise ValueError
            host, database, user = (parts[key] for key in ("host", "dbname", "user"))
            port = int(parts.get("port", "5432"))
            if not all((host, database, user)) or "," in host or not 1 <= port <= 65535:
                raise ValueError
            return UninstallTarget(host, port, database, user, parts.get("password"))
        except (KeyError, ValueError, TypeError, PsycopgError) as exc:
            # Never include raw DSN or the parser's potentially credential-bearing error.
            raise ValueError("Invalid DSN: specify host, port, database and user") from exc
    if state is not None:
        return UninstallTarget(state.database_host, state.database_port,
                               state.database_name, state.database_user)
    if args.keep_db:
        return None
    raise ValueError("No installation record or explicit DSN; refusing database removal")


def build_compose_down_command(state: InstallState) -> list[str] | None:
    """Build a shutdown command only for recorded Compose ownership."""
    if state.compose_project is None or state.compose_file is None:
        return None
    return ["docker", "compose", "-p", state.compose_project, "-f", state.compose_file, "down"]


def compose_down_env(dsn: str | None) -> dict[str, str]:
    """Environment for ``compose down`` on the recorded file.

    The installer's compose file requires ``HERMES_PG_PASSWORD`` to be non-empty
    during interpolation. ``down`` never connects to Postgres, so a supplied DSN's
    password is used when present, otherwise any existing value, otherwise an
    inert placeholder. The password is never recorded or printed.
    """
    env = os.environ.copy()
    password = urlsplit(dsn).password if dsn else None
    if password:
        env["HERMES_PG_PASSWORD"] = password
    elif not env.get("HERMES_PG_PASSWORD"):
        env["HERMES_PG_PASSWORD"] = "unused-by-compose-down"
    return env


def _matches_record(target: UninstallTarget | None, state: InstallState | None) -> bool:
    return target is not None and state is not None and (
        target.host, target.port, target.database, target.user
    ) == (state.database_host, state.database_port, state.database_name, state.database_user)


def _remove_empty_install_dir(home: Path) -> None:
    """Remove ~/.hermes/hermes-librarian (and a pre-1.8.0 ~/.hermes/hermes-memory)
    only when it is an empty real directory."""
    for name in ("hermes-librarian", "hermes-memory"):
        root = home / name
        if root.is_symlink() or not root.is_dir():
            continue
        if not any(root.iterdir()):
            root.rmdir()


def _remove_compose_record(home: Path) -> None:
    """Full uninstall: drop the recorded installed compose file this installer wrote."""
    folder = home / "compose"
    record = folder / "hermes-memory-installed.yml"
    if folder.is_symlink() or record.is_symlink() or not record.is_file():
        return
    record.unlink()
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()


def main(argv=None, *, home=None, runner=subprocess.run) -> int:
    parser = argparse.ArgumentParser(
        prog="hermes-librarian-uninstall",
        description="Uninstall The Hermes Librarian memory provider.",
    )
    parser.add_argument("--force", action="store_true", help="Skip confirmation prompt")
    parser.add_argument("--keep-db", action="store_true", help="Keep the database")
    plugin = parser.add_mutually_exclusive_group()
    plugin.add_argument("--keep-plugin", action="store_true", help="Keep plugin and skill directories")
    plugin.add_argument("--remove-plugin", action="store_true", help="Compatibility alias for default cleanup")
    parser.add_argument("--dsn", default=None, help="Explicit Postgres DSN of the database to drop")
    args = parser.parse_args(argv)
    home = Path(home) if home is not None else HERMES_HOME

    try:
        try:
            state = load_install_state(install_state_path(home))
        except ValueError:
            if args.dsn is None and not args.keep_db:
                raise
            print("Invalid installation record; recorded ownership is unavailable.")
            state = None
        target = resolve_uninstall_target(args, state)
    except (ValueError, OSError) as exc:
        print(f"Incomplete: uninstall refused: {exc}")
        return 1

    from castellan_hermes import preinstall
    # This run edits the profile's config.yaml too; contents it writes over
    # installer-written contents still count as the installer's.
    profile_before = preinstall.profile_file_hashes(home)

    if not args.force:
        if not sys.stdin.isatty():
            print("Incomplete: uninstall refused: no terminal to confirm; rerun with --force.")
            return 2
        answer = input("Disable the provider and uninstall the selected resources? [y/N]: ").strip().lower()
        if answer != "y":
            print("Uninstall cancelled.")
            return 0

    if target:
        print(f"Database target: {target.host}:{target.port}/{target.database} (user {target.user})")
    compose = build_compose_down_command(state) if state and _matches_record(target, state) else None
    if compose:
        if not args.keep_db:
            compose.append("--volumes")
        try:
            result = runner(compose, capture_output=True, text=True, env=compose_down_env(args.dsn))
        except OSError:
            print("Incomplete: Compose shutdown failed; uninstall stopped.")
            return 1
        if result.returncode != 0:
            print("Incomplete: Compose shutdown failed; uninstall stopped.")
            return 1

    failed = False
    print("Stopping graph API...")
    try:
        from hermes_librarian.graph_api import stop_daemon
        stop_daemon()
    except Exception:
        print("Graph API stop failed.")
        failed = True

    if not args.keep_db and not compose:
        assert target is not None
        env = os.environ.copy()
        for name in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGDATABASE", "PGUSER",
                     "PGPORT", "PGHOST", "PGOPTIONS", "PGPASSWORD"):
            env.pop(name, None)
        if target.password is not None:
            env["PGPASSWORD"] = target.password
        try:
            result = runner(["dropdb", "-h", target.host, "-p", str(target.port), "-U", target.user,
                             "--", target.database], capture_output=True, text=True, env=env)
        except OSError:
            result = None
        if result is None or result.returncode != 0:
            print("Database removal failed.")
            failed = True

    def safe_path(raw: str, candidates: tuple[Path, ...]) -> Path:
        path = Path(raw)
        if (path not in candidates
                or path.parent.resolve() != home.resolve() / path.parent.relative_to(home)):
            raise ValueError("recorded path is outside its expected location")
        if path.is_symlink() and path not in artifact_paths:
            raise ValueError("recorded configuration path is a symlink")
        return path

    from castellan_hermes.rename_migration import profile_roots
    roots = profile_roots(home)
    # New and pre-1.8.0 plugin and skill directories, in every profile.
    plugin_paths = tuple(root / "plugins" / name for root in roots
                         for name in ("hermes-librarian", "hybrid-age"))
    skill_paths = tuple(root / "skills" / name for root in roots
                        for name in ("hermes-librarian-setup", "librarian-setup"))
    artifact_paths = plugin_paths + skill_paths
    steps = []
    from castellan_hermes.plugin_lists import recorded_provider

    def restore_config(path: Path) -> None:
        # F1: put back the memory.provider recorded before the first install.
        remove_hybrid_age_config(path, previous_provider=recorded_provider(home, path))

    if state:
        # --keep-db retains the Postgres volume, which only the retained password can open.
        kept_env = {k: v for k, v in state.owned_env_fingerprints.items()
                    if not (args.keep_db and k == "HERMES_PG_PASSWORD")}
        # The rename migration adds HERMES_LIBRARIAN_* beside each HYBRID_AGE_*
        # line with the same value; remove the twin when its value still matches.
        for key, digest in list(kept_env.items()):
            if key.startswith("HYBRID_AGE_"):
                kept_env.setdefault("HERMES_LIBRARIAN_" + key[len("HYBRID_AGE_"):], digest)
            elif key.startswith("HERMES_LIBRARIAN_"):
                kept_env.setdefault("HYBRID_AGE_" + key[len("HERMES_LIBRARIAN_"):], digest)
        steps = [(state.env_paths, tuple(root / ".env" for root in roots),
                  lambda p: remove_owned_env_values(p, kept_env)),
                 (state.config_paths, tuple(root / "config.yaml" for root in roots),
                  restore_config)]
    if not args.keep_plugin:
        # Every plugin and skill directory this plugin ever used, new or
        # pre-1.8.0, recorded or not (a hybrid-age compatibility copy, for example).
        def remove_artifact(path):
            if path.is_symlink():
                path.unlink()
            elif path.exists():
                shutil.rmtree(path)
        recorded_plugins = tuple(Path(x) for x in (state.plugin_dirs if state else ()))
        recorded_skills = tuple(Path(x) for x in (state.skill_dirs if state else ()))
        steps.extend([(tuple(dict.fromkeys((*recorded_plugins, *plugin_paths))), plugin_paths, remove_artifact),
                      (tuple(dict.fromkeys((*recorded_skills, *skill_paths))), skill_paths, remove_artifact)])
    for paths, allowed, action in steps:
        for raw in paths:
            try:
                action(safe_path(raw, allowed))

            except (OSError, ValueError, yaml.YAMLError) as exc:
                print(f"Cleanup failed for {raw}: {type(exc).__name__}")
                failed = True

    # Config backups written by the v1.8.0 rename migration belong to this plugin.
    from castellan_hermes.rename_migration import BACKUP_MARK
    for root in roots:
        if root.is_symlink():
            continue
        for backup in sorted(root.glob("config.yaml" + BACKUP_MARK + "*")):
            try:
                if backup.is_file() or backup.is_symlink():
                    backup.unlink()
            except OSError as exc:
                print(f"Cleanup failed for {backup}: {type(exc).__name__}")
                failed = True

    try:
        from castellan_hermes.librarian_install import InstallError, remove_front_door
        remove_front_door(home)
    except InstallError as exc:
        print(f"Hermes Librarian: {exc}")
        failed = True
    except OSError:
        print("Hermes Librarian: front-door cleanup failed.")
        failed = True

    try:
        from castellan_hermes.plugin_lists import restore_plugins
        configs = []
        for raw in (state.config_paths if state else ()):
            candidate = Path(raw)
            if candidate in tuple(root / "config.yaml" for root in roots):
                configs.append(candidate)
        for root in roots:
            if root / "config.yaml" not in configs and (root / "config.yaml").is_file():
                configs.append(root / "config.yaml")
        if configs:
            used_snapshot = restore_plugins(home, configs)
            print("Restored plugins.enabled and plugins.disabled to their pre-install state."
                  if used_snapshot else
                  "Removed hermes-librarian (and hybrid-age) and pgvector from the Hermes plugin lists.")
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Plugin list restore failed: {type(exc).__name__}")
        failed = True

    before = None
    try:
        preinstall.remember_profile_files(home, profile_before)
        before = preinstall.load(home)
        # F6: the user's own values for keys the installer owns come back.
        for env_path in tuple(dict.fromkeys(root / ".env" for root in roots)):
            preinstall.restore_env(env_path, before)
        # F5: the librarian profile and folders the install created, and on a
        # full uninstall the database image it built.
        for note in preinstall.remove_created(home, before, full=not args.keep_db, runner=runner):
            print(note)
        _remove_empty_install_dir(home)
        if not args.keep_db:
            _remove_compose_record(home)
    except OSError as exc:
        print(f"Leftover cleanup failed: {type(exc).__name__}")
        failed = True

    # The gateway is a host-wide service; restarting it is the operator's call.
    # A running gateway keeps the removed plugin loaded until it restarts.
    print("Restart the Hermes gateway to unload the plugin: hermes gateway restart")
    if not failed and state is not None:
        try:
            install_state_path(home).unlink(missing_ok=True)
            (home / "hermes-memory-install.json").unlink(missing_ok=True)
            # --keep-db keeps the pre-install record with the database, so a
            # reinstall and a later full uninstall still know the original state.
            if not args.keep_db:
                preinstall.discard(home)
        except OSError:
            failed = True
    if failed:
        print("Incomplete: uninstall did not finish; installation record retained.")
        return 1
    print("Uninstall complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
