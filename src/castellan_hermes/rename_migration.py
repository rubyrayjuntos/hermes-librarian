"""Move a pre-1.8.0 install (``hybrid-age``) to the Hermes Librarian names.

Used by ``hermes-librarian-upgrade`` and by ``hermes-librarian-install`` when it
finds an older install, so either command migrates. Every step is idempotent:
a second run finds nothing left to change and writes nothing.

Steps:

1. Back up each ``config.yaml`` that will change, next to it, mode 0600.
2. ``memory.provider: hybrid-age`` becomes ``hermes-librarian``.
3. The ``hybrid_age:`` block becomes ``hermes_librarian:`` in place, and a
   ``dsn_env`` / ``embed_url_env`` naming an old ``HYBRID_AGE_*`` variable is
   renamed to the matching ``HERMES_LIBRARIAN_*`` variable.
4. Each old ``HYBRID_AGE_*`` line in the ``.env`` files gets a
   ``HERMES_LIBRARIAN_*`` line with the same value written right after it. The
   old line stays, so a downgrade keeps working. Values are never printed.
5. Plugin directories: ``plugins/hermes-librarian`` gets the new build. An
   existing ``plugins/hybrid-age`` stays as a real copy of the same build (never
   a symlink), so a config that still says ``hybrid-age`` keeps loading.
6. Skills: ``skills/librarian-setup`` becomes ``skills/hermes-librarian-setup``.
7. The install root ``~/.hermes/hermes-memory`` becomes ``~/.hermes/hermes-librarian``,
   and ``skills.external_dirs`` follows it.
8. State files: ``hermes-memory-install.json`` and
   ``hermes-memory-plugins-before.json`` are renamed.

Comments in ``config.yaml`` are kept: edits are line based (see ``yaml_text``).
"""

from __future__ import annotations

import datetime
import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Optional

import yaml

from hermes_librarian import yaml_text
# Names from before v1.8.0, kept here only for this one-time migration tool.
CONFIG_BLOCK = "hermes_librarian"
LEGACY_CONFIG_BLOCK = "hybrid_age"
PROVIDER_ID = "hermes-librarian"
LEGACY_PROVIDER_ID = "hybrid-age"
NEW_PREFIX = "HERMES_LIBRARIAN_"
OLD_PREFIX = "HYBRID_AGE_"


def new_env_name(name: str) -> str:
    """``HYBRID_AGE_X`` -> ``HERMES_LIBRARIAN_X``; other names unchanged."""
    return NEW_PREFIX + name[len(OLD_PREFIX):] if name.startswith(OLD_PREFIX) else name

LEGACY_SKILL = "librarian-setup"
SKILL = "hermes-librarian-setup"
LEGACY_INSTALL_ROOT = "hermes-memory"
INSTALL_ROOT = "hermes-librarian"
LEGACY_STATE_FILES = {
    "hermes-memory-install.json": "hermes-librarian-install.json",
    "hermes-memory-plugins-before.json": "hermes-librarian-plugins-before.json",
}
BACKUP_MARK = ".hermes-librarian-backup-"


def profile_roots(home: Path) -> tuple[Path, ...]:
    """The Hermes home and every profile directory."""
    roots = [home]
    profiles = home / "profiles"
    if profiles.is_dir():
        # Include symlinked profiles (and profiles under a symlinked
        # profiles dir) so the uninstaller's symlink check still sees them.
        roots.extend(sorted(p for p in profiles.iterdir() if p.is_dir()))
    return tuple(roots)


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeError):
        return None


def _write_private(path: Path, text: str) -> None:
    mode = (path.stat().st_mode & 0o777) if path.exists() else 0o600
    tmp = path.with_name(f".{path.name}.hermes-librarian-tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def legacy_install_present(home: Path) -> bool:
    """True when anything from a pre-1.8.0 install is still under ``home``."""
    if (home / "hermes-memory-install.json").exists():
        return True
    if (home / LEGACY_INSTALL_ROOT).is_dir():
        return True
    for root in profile_roots(home):
        if (root / "plugins" / LEGACY_PROVIDER_ID).exists():
            return True
        if (root / "skills" / LEGACY_SKILL).exists():
            return True
        if root.is_symlink():
            continue
        text = _read(root / "config.yaml")
        if text is not None:
            try:
                doc = yaml.safe_load(text) or {}
            except yaml.YAMLError:
                doc = {}
            if isinstance(doc, dict) and (
                LEGACY_CONFIG_BLOCK in doc
                or (isinstance(doc.get("memory"), dict)
                    and doc["memory"].get("provider") == LEGACY_PROVIDER_ID)
            ):
                return True
    return False


def backup_config(path: Path, stamp: Optional[str] = None) -> Optional[Path]:
    if path.is_symlink() or not path.is_file():
        return None
    stamp = stamp or datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    backup = path.with_name(path.name + BACKUP_MARK + stamp)
    if not backup.exists():
        shutil.copy2(path, backup)
        os.chmod(backup, 0o600)
    return backup


def _rename_env_refs_in_block(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        m = re.match(r"^(\s+(?:dsn_env|embed_url_env|extract_url_env|extract_key_env):\s*)(['\"]?)(HYBRID_AGE_[A-Z0-9_]+)(['\"]?)(\s*(?:#.*)?)$", line)
        if m:
            line = f"{m.group(1)}{m.group(2)}{new_env_name(m.group(3))}{m.group(4)}{m.group(5)}"
        out.append(line)
    return out


def migrate_config_text(text: str, home: Path) -> str:
    """Return ``text`` with old names migrated. Pure; comments are kept."""
    new = yaml_text.set_memory_provider(text, PROVIDER_ID, only_if_in={LEGACY_PROVIDER_ID})
    lines = new.splitlines()
    legacy = yaml_text.top_level_block(lines, LEGACY_CONFIG_BLOCK)
    current = yaml_text.top_level_block(lines, CONFIG_BLOCK)
    if legacy is not None and current is None:
        start, end = legacy
        body = _rename_env_refs_in_block(lines[start:end])
        body[0] = CONFIG_BLOCK + ":" + body[0][len(LEGACY_CONFIG_BLOCK) + 1:]
        lines[start:end] = body
        new = "\n".join(lines) + ("\n" if new.endswith("\n") else "")
    elif legacy is not None and current is not None:
        new = yaml_text.remove_top_level_block(new, LEGACY_CONFIG_BLOCK)
    elif current is not None:
        start, end = current
        lines = new.splitlines()
        lines[start:end] = _rename_env_refs_in_block(lines[start:end])
        new = "\n".join(lines) + ("\n" if new.endswith("\n") else "")
    new = _rename_plugin_list_entries(new)
    old_skills = str(home / LEGACY_INSTALL_ROOT / "skills")
    new_skills = str(home / INSTALL_ROOT / "skills")
    if old_skills in new:
        new = "\n".join(
            (line.replace(old_skills, new_skills) if "external" in line or old_skills in line else line)
            for line in new.splitlines()
        ) + ("\n" if new.endswith("\n") else "")
    return new


def _rename_plugin_list_entries(text: str) -> str:
    """In the ``plugins:`` lists, rename a ``hybrid-age`` item to ``hermes-librarian``.

    Line based, so comments stay. Handles block lists and inline ``[a, b]`` lists.
    """
    lines = text.splitlines()
    span = yaml_text.top_level_block(lines, "plugins")
    if span is None:
        return text
    start, end = span
    item = re.compile(r"^(\s+-\s*)(['\"]?)hybrid-age(['\"]?)(\s*(?:#.*)?)$")
    inline = re.compile(r"^(\s+(?:enabled|disabled):\s*)\[(.*)\](\s*(?:#.*)?)$")
    for i in range(start + 1, end):
        line = lines[i]
        m = item.match(line)
        if m:
            lines[i] = f"{m.group(1)}{m.group(2)}{PROVIDER_ID}{m.group(3)}{m.group(4)}"
            continue
        m = inline.match(line)
        if m:
            items = []
            for raw in m.group(2).split(","):
                token = raw.strip()
                bare = token.strip("'\"")
                items.append(token.replace(LEGACY_PROVIDER_ID, PROVIDER_ID) if bare == LEGACY_PROVIDER_ID else token)
            lines[i] = m.group(1) + "[" + ", ".join(items) + "]" + m.group(3)
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def _config_ok(before: str, after: str) -> bool:
    """The migrated text must parse, and differ from the old only in the renamed keys."""
    try:
        a = yaml.safe_load(before) if before.strip() else {}
        b = yaml.safe_load(after) if after.strip() else {}
    except yaml.YAMLError:
        return False
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    a_keys = set(a) - {LEGACY_CONFIG_BLOCK}
    b_keys = set(b) - {CONFIG_BLOCK}
    return a_keys == b_keys


def migrate_configs(home: Path, *, dry_run: bool = False) -> list[str]:
    changed: list[str] = []
    stamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    for root in profile_roots(home):
        path = root / "config.yaml"
        if root.is_symlink() or path.is_symlink():
            continue
        text = _read(path)
        if text is None:
            continue
        new = migrate_config_text(text, home)
        if new == text:
            continue
        if not _config_ok(text, new):
            continue
        changed.append(str(path))
        if dry_run:
            continue
        backup_config(path, stamp)
        _write_private(path, new)
    return changed


def migrate_env_text(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Add ``HERMES_LIBRARIAN_*`` beside each ``HYBRID_AGE_*``. Returns (text, [(old, new)])."""
    lines = text.splitlines()
    present = set()
    for line in lines:
        s = line.strip()
        if s.startswith("export "):
            s = s[7:].strip()
        if s and not s.startswith("#") and "=" in s:
            present.add(s.split("=", 1)[0].strip())
    out: list[str] = []
    added: list[tuple[str, str]] = []
    for line in lines:
        out.append(line)
        s = line.strip()
        prefix = ""
        if s.startswith("export "):
            prefix = "export "
            s = s[7:].strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key = s.split("=", 1)[0].strip()
        if not key.startswith(OLD_PREFIX):
            continue
        new_key = NEW_PREFIX + key[len(OLD_PREFIX):]
        if new_key in present:
            continue
        value = s.split("=", 1)[1]
        out.append(f"{prefix}{new_key}={value}")
        present.add(new_key)
        added.append((key, new_key))
    result = "\n".join(out) + ("\n" if text.endswith("\n") or not text else "")
    return result, added


def migrate_env_files(home: Path, *, dry_run: bool = False) -> dict[str, list[tuple[str, str]]]:
    report: dict[str, list[tuple[str, str]]] = {}
    for root in profile_roots(home):
        path = root / ".env"
        if root.is_symlink() or path.is_symlink():
            continue
        text = _read(path)
        if text is None:
            continue
        new, added = migrate_env_text(text)
        if not added:
            continue
        report[str(path)] = added
        if not dry_run:
            _write_private(path, new)
    return report


def _replace_dir_with_copy(src: Path, dest: Path) -> None:
    """Real copy, never a symlink."""
    if dest.is_symlink() or dest.is_file():
        dest.unlink()
    elif dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest, symlinks=False,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def migrate_skills(home: Path, *, dry_run: bool = False) -> list[str]:
    moved: list[str] = []
    for root in profile_roots(home):
        old = root / "skills" / LEGACY_SKILL
        new = root / "skills" / SKILL
        if root.is_symlink() or (root / "skills").is_symlink():
            continue
        if not old.is_dir():
            continue
        moved.append(str(old))
        if dry_run:
            continue
        if old.is_symlink():
            old.unlink()
            continue
        if not new.exists():
            _replace_dir_with_copy(old, new)
        shutil.rmtree(old)
    return moved


def migrate_install_root(home: Path, *, dry_run: bool = False) -> bool:
    old = home / LEGACY_INSTALL_ROOT
    new = home / INSTALL_ROOT
    if not old.is_dir() or old.is_symlink():
        return False
    if dry_run:
        return True
    new.mkdir(parents=True, exist_ok=True)
    for child in list(old.iterdir()):
        if child.name == "venv":
            # A venv records its own absolute path in scripts; rebuild it later instead.
            continue
        target = new / child.name
        if not target.exists():
            shutil.move(str(child), str(target))
    skill_old = new / "skills" / LEGACY_SKILL
    if skill_old.is_dir():
        skill_new = new / "skills" / SKILL
        if not skill_new.exists():
            shutil.move(str(skill_old), str(skill_new))
        else:
            shutil.rmtree(skill_old)
    venv = old / "venv"
    if venv.is_dir() and not venv.is_symlink():
        shutil.rmtree(venv)
    elif venv.is_symlink():
        venv.unlink()
    if old.is_dir() and not any(old.iterdir()):
        old.rmdir()
    return True


def migrate_state_files(home: Path, *, dry_run: bool = False) -> list[str]:
    moved: list[str] = []
    for old_name, new_name in LEGACY_STATE_FILES.items():
        old = home / old_name
        new = home / new_name
        if not old.is_file() or old.is_symlink():
            continue
        moved.append(old_name)
        if dry_run:
            continue
        if new.exists():
            old.unlink()
        else:
            os.replace(old, new)
    return moved


def legacy_plugin_dirs(home: Path) -> list[Path]:
    return [root / "plugins" / LEGACY_PROVIDER_ID for root in profile_roots(home)
            if (root / "plugins" / LEGACY_PROVIDER_ID).exists()
            or (root / "plugins" / LEGACY_PROVIDER_ID).is_symlink()]


def new_plugin_dirs(home: Path) -> list[Path]:
    """Where the new plugin goes: the Hermes home, plus the profile dirs that
    already hold a plugin copy (old or new), plus the librarian profile if it exists."""
    dirs = [home / "plugins" / PROVIDER_ID]
    for root in profile_roots(home)[1:]:
        plugins = root / "plugins"
        if (plugins / LEGACY_PROVIDER_ID).exists() or (plugins / PROVIDER_ID).exists() \
                or root.name == "librarian":
            dirs.append(plugins / PROVIDER_ID)
    return dirs


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def run_migration(home: Path, *, dry_run: bool = False) -> dict:
    """Config, env, skills, install root and state files. Plugin copies are the
    caller's job, because they need the pinned build."""
    home = Path(home)
    report = {
        "configs": migrate_configs(home, dry_run=dry_run),
        "env": migrate_env_files(home, dry_run=dry_run),
        "skills": migrate_skills(home, dry_run=dry_run),
        "install_root": migrate_install_root(home, dry_run=dry_run),
        "state_files": migrate_state_files(home, dry_run=dry_run),
    }
    return report


def format_report(report: dict) -> str:
    lines = []
    for path in report.get("configs", []):
        lines.append(f"    config migrated: {path}")
    for path, pairs in report.get("env", {}).items():
        names = ", ".join(f"{old} -> {new}" for old, new in pairs)
        lines.append(f"    env names added in {path}: {names}")
    for path in report.get("skills", []):
        lines.append(f"    skill moved: {path} -> {SKILL}")
    if report.get("install_root"):
        lines.append(f"    install folder moved: {LEGACY_INSTALL_ROOT} -> {INSTALL_ROOT}")
    for name in report.get("state_files", []):
        lines.append(f"    state file renamed: {name} -> {LEGACY_STATE_FILES[name]}")
    return "\n".join(lines) if lines else "    nothing to migrate (already on Hermes Librarian names)"
