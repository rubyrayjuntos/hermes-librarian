"""Remove only configuration still owned by The Hermes Librarian installer."""

import hashlib
from pathlib import Path

import yaml

from . import yaml_text

BLOCK_KEYS = ("hermes_librarian", "hybrid_age")
PROVIDER_IDS = ("hermes-librarian", "hybrid-age")


def remove_owned_env_values(path: Path, expected: dict[str, str]) -> None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except FileNotFoundError:
        return
    kept = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("export "):
            stripped = stripped[7:].strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            if hashlib.sha256(value.strip().encode("utf-8")).hexdigest() == expected.get(key.strip()):
                continue
        kept.append(line)
    if kept != lines:
        path.write_text("".join(kept), encoding="utf-8")


def remove_hybrid_age_config(path: Path) -> None:
    """Drop the ``hermes_librarian:`` block (and a pre-1.8.0 ``hybrid_age:`` block)
    and reset ``memory.provider`` when it names this plugin.

    Line based, so comments elsewhere in the file stay.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return
    config = yaml.safe_load(text)
    if config is None:
        return
    if not isinstance(config, dict):
        raise ValueError("Config is not a mapping")
    changed = any(key in config for key in BLOCK_KEYS)
    memory = config.get("memory")
    reset_provider = isinstance(memory, dict) and memory.get("provider") in PROVIDER_IDS
    if not changed and not reset_provider:
        return
    anchored = "&" in text
    new = text
    for key in BLOCK_KEYS:
        if key in config:
            new = yaml_text.remove_top_level_block(new, key)
    if reset_provider:
        new = yaml_text.set_memory_provider(new, "built-in", only_if_in=set(PROVIDER_IDS))
    try:
        check = yaml.safe_load(new) if new.strip() else {}
        ok = isinstance(check, dict) and not any(key in check for key in BLOCK_KEYS)
        if ok and reset_provider:
            ok = (check.get("memory") or {}).get("provider") == "built-in"
    except yaml.YAMLError:
        ok = False
    if anchored:
        ok = False  # anchors/aliases: keep the parsed-copy behaviour (aliases stay independent)
    if not ok:
        config = dict(config)
        for key in BLOCK_KEYS:
            config.pop(key, None)
        if reset_provider:
            memory = dict(memory)
            memory["provider"] = "built-in"
            config["memory"] = memory
        new = yaml.safe_dump(config, sort_keys=False)
    path.write_text(new, encoding="utf-8")


remove_plugin_config = remove_hybrid_age_config
