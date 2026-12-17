"""What the Hermes home looked like before the first install, so uninstall can put it back.

Recorded once, before the installer changes anything, and only when no earlier
install exists (an older install already changed things, so the home is no
longer the user's own state):

* the user's own values for keys the installer owns in each ``.env`` (F6);
* which folders already existed: the installer creates ``plugins``, ``run``
  and the ``librarian`` profile when they are missing (F5). A full uninstall
  removes the ones it created; ``--keep-db`` keeps the profile, whose ``.env``
  holds the kept database's password;
* whether the installed database image was already on the machine (F5).

The file is ``~/.hermes/hermes-librarian-preinstall.json``, mode 0600, next to
the ``.env`` files whose values it may copy. A full uninstall uses it and
deletes it. ``--keep-db`` keeps it with the database, so a reinstall and a
later full uninstall still know the original state.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

SNAPSHOT_NAME = "hermes-librarian-preinstall.json"
IMAGE = "hermes-memory-postgres:local"
# Folders the installer (or Hermes, at its request) creates when missing.
TRACKED_DIRS = ("plugins", "run", "profiles", "profiles/librarian")
# Files in a profile that do not by themselves mean the user worked in it.
_PROFILE_SCAFFOLD = frozenset({"SOUL.md", "config.yaml", ".env"})
# Scaffold files whose contents are checked against what the installer wrote.
_PROFILE_FINGERPRINTED = ("SOUL.md", "config.yaml")
_PROFILE_SCAFFOLD_DIRS = frozenset({"logs"})


def snapshot_path(home: Path) -> Path:
    return Path(home) / SNAPSHOT_NAME


def _env_values(path: Path, keys: frozenset[str]) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeError):
        return {}
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            key = key.strip()
            if key in keys and key not in values:
                values[key] = value.strip()
    return values


def image_present(runner=subprocess.run) -> bool | None:
    """True or False when Docker answers; None when it cannot be asked."""
    if runner is None or shutil.which("docker") is None:
        return None
    try:
        result = runner(["docker", "image", "inspect", IMAGE], capture_output=True, text=True)
    except OSError:
        return None
    return result.returncode == 0


def record(home: Path, env_paths, owned_keys, *, installed_before: bool,
           runner=subprocess.run) -> None:
    """Write the snapshot unless one exists or an earlier install already changed the home."""
    home = Path(home)
    path = snapshot_path(home)
    if path.exists() or path.is_symlink() or installed_before:
        return
    payload = {
        "version": 1,
        "env": {str(p): _env_values(Path(p), frozenset(owned_keys)) for p in env_paths},
        "dirs": {rel: (home / rel).exists() for rel in TRACKED_DIRS},
        "image_present": image_present(runner),
    }
    _write(home, payload)


def _write(home: Path, payload: dict) -> None:
    home.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + SNAPSHOT_NAME + ".", dir=home)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True, indent=2)
            stream.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, snapshot_path(home))
    finally:
        Path(temporary).unlink(missing_ok=True)


def profile_file_hashes(home: Path) -> dict[str, str | None]:
    """SHA-256 of each fingerprinted scaffold file in the librarian profile (None if absent)."""
    profile = Path(home) / "profiles" / "librarian"
    hashes: dict[str, str | None] = {}
    for name in _PROFILE_FINGERPRINTED:
        target = profile / name
        if target.is_symlink() or not target.is_file():
            hashes[name] = None
        else:
            hashes[name] = hashlib.sha256(target.read_bytes()).hexdigest()
    return hashes


def remember_profile_files(home: Path, before: dict[str, str | None] | None) -> None:
    """Record the scaffold contents this install run wrote into a profile it created.

    ``before`` is :func:`profile_file_hashes` taken before the run changed
    anything. A file's new contents count as the installer's only when the
    file was absent before the run or still held contents the installer had
    written; a file the user edited in between is never adopted, so a full
    uninstall keeps the profile instead of deleting the user's edits.
    """
    if before is None:
        return
    home = Path(home)
    snapshot = load(home)
    if snapshot is None or (snapshot.get("dirs") or {}).get("profiles/librarian") is not False:
        return
    known = snapshot.get("profile_files")
    if not isinstance(known, dict):
        known = {}
    changed = False
    for name, after in profile_file_hashes(home).items():
        if after is None:
            continue
        seen = [h for h in known.get(name, []) if isinstance(h, str)]
        if before.get(name) is None or before.get(name) in seen:
            if after not in seen:
                seen.append(after)
                changed = True
        known[name] = seen
    if changed:
        snapshot["profile_files"] = known
        _write(home, snapshot)


def load(home: Path) -> dict | None:
    path = snapshot_path(home)
    if path.is_symlink():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, UnicodeError):
        return None
    if not isinstance(payload, dict) or payload.get("version") != 1:
        return None
    return payload


def restore_env(path: Path, snapshot: dict | None) -> None:
    """Put back the user's own value for each owned key the uninstall removed (F6).

    A key still present is left alone: it is a value the user set after the
    install, or the password ``--keep-db`` keeps on purpose.
    """
    if snapshot is None or path.is_symlink():
        return
    before = (snapshot.get("env") or {}).get(str(path))
    if not isinstance(before, dict) or not before:
        return
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    present = set(_env_values(path, frozenset(before)))
    missing = [(k, v) for k, v in before.items()
               if isinstance(k, str) and isinstance(v, str) and k not in present]
    if not missing:
        return
    if text and not text.endswith("\n"):
        text += "\n"
    text += "".join(f"{key}={value}\n" for key, value in missing)
    path.write_text(text, encoding="utf-8")


def profile_holds_user_data(profile: Path, known: dict | None = None) -> bool:
    """True when anything in the profile looks like the user's own work.

    Hermes writes SOUL.md, config.yaml, an empty .env, empty folders and logs
    when a profile is created. Anything else (sessions, memories, a non-empty
    .env, a state database) means the profile was used, so it stays. SOUL.md
    and config.yaml count as the user's unless their contents match one the
    installer recorded in ``known`` (name -> list of SHA-256).
    """
    known = known if isinstance(known, dict) else {}
    for root, dirs, files in os.walk(profile):
        rel_root = Path(root).relative_to(profile)
        if rel_root.parts and rel_root.parts[0] in _PROFILE_SCAFFOLD_DIRS:
            continue
        for name in files:
            if rel_root.parts or name not in _PROFILE_SCAFFOLD:
                return True
            if name in _PROFILE_FINGERPRINTED:
                target = Path(root) / name
                if target.is_symlink():
                    return True
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                if digest not in (known.get(name) or []):
                    return True
            if name == ".env":
                # Keys the installer owns do not count: --keep-db leaves the
                # database password here on purpose.
                from castellan_hermes.install_state import OWNED_ENV_KEYS
                text = (Path(root) / name).read_text(encoding="utf-8", errors="replace")
                for line in text.splitlines():
                    stripped = line.strip()
                    if not stripped or stripped.startswith("#"):
                        continue
                    if stripped.split("=", 1)[0].strip() not in OWNED_ENV_KEYS:
                        return True
    return False


def remove_created(home: Path, snapshot: dict | None, *, full: bool,
                   runner=subprocess.run) -> list[str]:
    """Remove what the install created and nothing else (F5). Returns notes to print."""
    notes: list[str] = []
    if snapshot is None:
        return notes
    home = Path(home)
    existed = snapshot.get("dirs") or {}
    profile = home / "profiles" / "librarian"
    # --keep-db keeps the profile: its .env holds the password of the kept database.
    if (full and existed.get("profiles/librarian") is False and profile.is_dir()
            and not profile.is_symlink()):
        if profile_holds_user_data(profile, snapshot.get("profile_files")):
            notes.append(f"Kept {profile}: it holds sessions or files of your own.")
        else:
            shutil.rmtree(profile)
    for rel in ("profiles", "plugins", "run"):
        folder = home / rel
        if (existed.get(rel) is False and folder.is_dir() and not folder.is_symlink()
                and not any(folder.iterdir())):
            folder.rmdir()
    if full and snapshot.get("image_present") is False:
        try:
            result = runner(["docker", "image", "rm", IMAGE], capture_output=True, text=True)
        except OSError:
            result = None
        if result is None or result.returncode != 0:
            notes.append(f"Docker image {IMAGE} was not removed (in use or Docker unavailable).")
    return notes


def discard(home: Path) -> None:
    path = snapshot_path(home)
    if path.is_file() and not path.is_symlink():
        path.unlink()
