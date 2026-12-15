"""Remember and restore what the installer changes in the user's Hermes config.

The installer enables hybrid-age and disables pgvector through
"hermes config set", which replaces both lists, and selects hybrid-age as
memory.provider. The lists and the provider as they were before the first
install are saved here (plugin and provider names only, never other config
values) so uninstall can put them back.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import yaml

SNAPSHOT_NAME = "hermes-memory-plugins-before.json"
LIST_KEYS = ("enabled", "disabled")
OUR_ENABLED = "hybrid-age"
OUR_DISABLED = "pgvector"


def snapshot_path(home: Path) -> Path:
    return Path(home) / SNAPSHOT_NAME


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
    path = snapshot_path(home)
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


def _provider_entry(config: dict | None) -> dict | None:
    """What memory.provider was before install; None when it cannot be told.

    ``{"memory": False}``: no ``memory`` mapping at all.
    ``{"memory": True, "provider": None}``: a mapping without a provider key.
    ``{"memory": True, "provider": "<name>"}``: that provider was selected.
    """
    memory = (config or {}).get("memory")
    if memory is None:
        return {"memory": False}
    if not isinstance(memory, dict):
        return None
    provider = memory.get("provider")
    if provider is None:
        return {"memory": True, "provider": None}
    if isinstance(provider, str) and provider.strip() and provider != OUR_ENABLED:
        return {"memory": True, "provider": provider}
    return None


def record_preinstall_plugins(home: Path, config_paths, *, installed_before: bool = False) -> None:
    """Save both lists and memory.provider once, before the installer first changes them.

    A snapshot already on disk is kept: a reinstall or upgrade while installed
    must not record the installer's own lists as the prior state.
    """
    path = snapshot_path(home)
    if path.exists() or path.is_symlink():
        return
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
        entry: dict[str, object] = {}
        for key in LIST_KEYS:
            entry[key] = _names(plugins.get(key)) if isinstance(plugins, dict) else None
        entry["memory_provider"] = _provider_entry(config)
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


def previous_provider(home: Path, config_path: Path) -> dict | None:
    """The memory.provider entry saved before the first install, or None if none was saved.

    Snapshots written by v1.7.2 and earlier have no provider entry: None.
    """
    snapshot = _read_snapshot(home)
    if snapshot is None:
        return None
    entry = snapshot.get(str(config_path))
    if not isinstance(entry, dict):
        return None
    saved = entry.get("memory_provider")
    if not isinstance(saved, dict) or not isinstance(saved.get("memory"), bool):
        return None
    if saved["memory"] is False:
        return {"memory": False}
    provider = saved.get("provider")
    if provider is None or (isinstance(provider, str) and provider.strip() and provider != OUR_ENABLED):
        return {"memory": True, "provider": provider}
    return None


def _restore_from_snapshot(config_path: Path, entry: dict) -> None:
    config = _load(config_path)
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
    _dump(config_path, config)


def _fallback(config_path: Path) -> None:
    """No snapshot (installed before it existed): drop only our two entries."""
    config = _load(config_path)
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
    if isinstance(enabled, list) and OUR_ENABLED in enabled:
        remaining = [item for item in enabled if item != OUR_ENABLED]
        if not remaining:
            defaults = _names(config.get("_default_plugins_installed"))
            if defaults:
                remaining = [item for item in defaults if item != OUR_ENABLED]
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
        _dump(config_path, config)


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
    path = snapshot_path(home)
    if path.is_file() and not path.is_symlink():
        path.unlink()
    return snapshot is not None
