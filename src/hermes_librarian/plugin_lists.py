"""Remember and restore the Hermes plugins.enabled / plugins.disabled lists.

The installer enables hybrid-age and disables pgvector through
"hermes config set", which replaces both lists. The lists as they were before
the first install are saved here (plugin names only, never other config values)
so uninstall can put them back.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path

import yaml

SNAPSHOT_NAME = "hermes-librarian-plugins-before.json"
LEGACY_SNAPSHOT_NAME = "hermes-memory-plugins-before.json"
LIST_KEYS = ("enabled", "disabled")
OUR_ENABLED = "hermes-librarian"
LEGACY_ENABLED = "hybrid-age"
OUR_DISABLED = "pgvector"
OUR_PROVIDERS = ("hermes-librarian", "hybrid-age")


class _NotRecorded:
    def __repr__(self) -> str:
        return "NOT_RECORDED"


# No snapshot, or a snapshot written before the provider was recorded (F1).
NOT_RECORDED = _NotRecorded()


def snapshot_path(home: Path) -> Path:
    """Where a new snapshot is written."""
    return Path(home) / SNAPSHOT_NAME


def existing_snapshot_path(home: Path) -> Path:
    """The snapshot to read: the new name, else a pre-1.8.0 snapshot."""
    path = snapshot_path(home)
    legacy = Path(home) / LEGACY_SNAPSHOT_NAME
    if not path.exists() and legacy.exists():
        return legacy
    return path


def _load(path: Path) -> dict | None:
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ValueError("Config is not a mapping")
    return loaded


def _dump(path: Path, config: dict) -> None:
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def _write_lists(path: Path, config: dict, plugins_after: dict) -> None:
    """Write the plugins lists in ``plugins_after`` while keeping comments (F7).

    ``config`` is the parsed document before the change. Falls back to
    ``yaml.safe_dump`` when the file layout is not a plain block mapping.
    """
    from hermes_librarian import yaml_text

    text = path.read_text(encoding="utf-8")
    new = text
    for key in LIST_KEYS:
        before = (config.get("plugins") or {}).get(key) if isinstance(config.get("plugins"), dict) else None
        after = plugins_after.get(key)
        if before == after and (key in plugins_after) == (
                isinstance(config.get("plugins"), dict) and key in config["plugins"]):
            continue
        edited = yaml_text.set_nested_key(new, "plugins", key, after if key in plugins_after else None)
        if edited is None:
            fallback = dict(config)
            if plugins_after:
                fallback["plugins"] = plugins_after
            else:
                fallback.pop("plugins", None)
            _dump(path, fallback)
            return
        new = edited
    if new != text:
        path.write_text(new, encoding="utf-8")


def _names(value: object) -> list[str] | None:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    return None


def _string_list(value: str) -> list[str] | None:
    import ast
    try:
        parsed = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return None
    return _names(parsed)


def _read_snapshot(home: Path) -> dict[str, dict] | None:
    path = existing_snapshot_path(home)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, UnicodeError):
        return None
    if not isinstance(payload, dict) or payload.get("version") != 1:
        return None
    configs = payload.get("configs")
    if not isinstance(configs, dict):
        return None
    return configs


def _redirected(home: Path, cfg_path: Path) -> bool:
    """True when the config or one of its parent folders is a symlink.

    Same rule as safe_path in uninstall_cli: the resolved parent must be
    the expected location under the resolved Hermes home.
    """
    home = Path(home)
    try:
        relative_parent = cfg_path.parent.relative_to(home)
    except ValueError:
        return True
    return (cfg_path.is_symlink()
            or cfg_path.parent.resolve() != home.resolve() / relative_parent)


def record_preinstall_plugins(home: Path, config_paths, *, installed_before: bool = False) -> None:
    """Save both lists once, before the installer first changes them.

    A snapshot already on disk is kept: a reinstall or upgrade while installed
    must not record the installer's own lists as the prior state.
    """
    path = existing_snapshot_path(home)
    if path.exists() or path.is_symlink():
        return
    path = snapshot_path(home)
    if installed_before:
        # An install record exists but no snapshot: an older version installed
        # and already replaced the lists, so the current lists are not the
        # pre-install state. Leave no snapshot; uninstall uses the fallback.
        return
    configs: dict[str, dict] = {}
    for raw in config_paths:
        cfg_path = Path(raw)
        if _redirected(home, cfg_path):
            continue
        config = _load(cfg_path)
        plugins = (config or {}).get("plugins")
        entry: dict[str, list[str] | None] = {}
        for key in LIST_KEYS:
            entry[key] = _names(plugins.get(key)) if isinstance(plugins, dict) else None
        memory = (config or {}).get("memory")
        provider = memory.get("provider") if isinstance(memory, dict) else None
        # None means the key was absent before the install (F1).
        entry["memory_provider"] = provider if isinstance(provider, str) else None
        configs[str(cfg_path)] = entry
    fd, temporary = tempfile.mkstemp(prefix="." + SNAPSHOT_NAME + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"version": 1, "configs": configs}, stream, sort_keys=True, indent=2)
            stream.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _restore_from_snapshot(config_path: Path, entry: dict) -> None:
    config = _load(config_path)
    original = copy.deepcopy(config)
    if config is None:
        return
    plugins = config.get("plugins")
    if plugins is None:
        plugins = {}
    if not isinstance(plugins, dict):
        return
    plugins = dict(plugins)
    for key in LIST_KEYS:
        prior = entry.get(key)
        if prior is None:
            plugins.pop(key, None)
        elif isinstance(prior, list) and all(isinstance(item, str) for item in prior):
            plugins[key] = list(prior)
    if plugins:
        config["plugins"] = plugins
    else:
        config.pop("plugins", None)
    _write_lists(config_path, original, plugins)


def _fallback(config_path: Path) -> None:
    """No snapshot (installed before it existed): drop only our two entries."""
    config = _load(config_path)
    original = copy.deepcopy(config)
    if config is None:
        return
    plugins = config.get("plugins")
    if not isinstance(plugins, dict):
        return
    plugins = dict(plugins)
    changed = False
    # Older Hermes stored the installer's "['hybrid-age']" as a string.
    for key in LIST_KEYS:
        value = plugins.get(key)
        if isinstance(value, str) and _string_list(value) is not None:
            plugins[key] = _string_list(value)
            changed = True
    enabled = plugins.get("enabled")
    ours = (OUR_ENABLED, LEGACY_ENABLED)
    if isinstance(enabled, list) and any(item in ours for item in enabled):
        remaining = [item for item in enabled if item not in ours]
        if not remaining:
            defaults = _names(config.get("_default_plugins_installed"))
            if defaults:
                remaining = [item for item in defaults if item not in ours]
        if remaining:
            plugins["enabled"] = remaining
        else:
            # A missing key lets Hermes grandfather installed plugins; [] enables none.
            plugins.pop("enabled", None)
        changed = True
    disabled = plugins.get("disabled")
    if isinstance(disabled, list) and OUR_DISABLED in disabled:
        remaining = [item for item in disabled if item != OUR_DISABLED]
        if remaining:
            plugins["disabled"] = remaining
        else:
            # The pre-install config usually had no plugins.disabled key at all.
            plugins.pop("disabled", None)
        changed = True
    if changed:
        if plugins:
            config["plugins"] = plugins
        else:
            config.pop("plugins", None)
        _write_lists(config_path, original, plugins)


def restore_plugins(home: Path, config_paths) -> bool:
    """Restore the recorded lists; without a record, remove only our entries.

    Returns True when a snapshot was used. The snapshot is deleted afterwards.
    """
    paths = [Path(raw) for raw in config_paths]
    if any(_redirected(home, cfg_path) for cfg_path in paths):
        raise ValueError("config path is redirected by a symlink")
    snapshot = _read_snapshot(home)
    for cfg_path in paths:
        entry = snapshot.get(str(cfg_path)) if snapshot is not None else None
        if isinstance(entry, dict):
            _restore_from_snapshot(cfg_path, entry)
        else:
            _fallback(cfg_path)
    for path in (snapshot_path(home), Path(home) / LEGACY_SNAPSHOT_NAME):
        if path.is_file() and not path.is_symlink():
            path.unlink()
    return snapshot is not None


def recorded_provider(home: Path, config_path: Path):
    """The ``memory.provider`` saved before the first install for ``config_path``.

    Returns the provider name, None when the key was absent, or NOT_RECORDED
    when there is no snapshot or it predates provider recording.
    """
    snapshot = _read_snapshot(Path(home))
    if snapshot is None:
        return NOT_RECORDED
    entry = snapshot.get(str(config_path))
    if not isinstance(entry, dict) or "memory_provider" not in entry:
        return NOT_RECORDED
    value = entry["memory_provider"]
    return value if isinstance(value, str) or value is None else NOT_RECORDED
