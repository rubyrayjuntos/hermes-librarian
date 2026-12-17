"""Remove only configuration still owned by The Hermes Librarian installer."""

import hashlib
from pathlib import Path

import yaml

from hermes_librarian import yaml_text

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


class _Unset:
    pass


#: ``previous_provider`` value meaning the install recorded no provider.
NOT_RECORDED = _Unset()
#: ``previous_provider`` value meaning the user had no ``memory.provider`` key.
ABSENT = None


def remove_hybrid_age_config(path: Path, *, previous_provider=NOT_RECORDED) -> None:
    """Drop the ``hermes_librarian:`` block (and a pre-1.8.0 ``hybrid_age:`` block)
    and reset ``memory.provider`` when it names this plugin.

    ``previous_provider`` is the value recorded before the first install (F1):
    a provider name restores it, ``None`` removes the key, and NOT_RECORDED
    falls back to ``built-in``. A recorded value that is this plugin itself
    also falls back to ``built-in``.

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
    target = "built-in"
    remove_key = False
    if ((previous_provider is None or isinstance(previous_provider, str))
            and (previous_provider is None or isinstance(previous_provider, str))
            and previous_provider not in PROVIDER_IDS):
        if previous_provider is None:
            remove_key = True
        else:
            target = previous_provider
    if reset_provider:
        if remove_key:
            new = yaml_text.remove_memory_provider(new, only_if_in=set(PROVIDER_IDS))
        else:
            new = yaml_text.set_memory_provider(new, target, only_if_in=set(PROVIDER_IDS))
    try:
        check = yaml.safe_load(new) if new.strip() else {}
        ok = isinstance(check, dict) and not any(key in check for key in BLOCK_KEYS)
        if ok and reset_provider:
            after = (check.get("memory") or {}).get("provider")
            ok = ("provider" not in (check.get("memory") or {})) if remove_key else after == target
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
            if remove_key:
                memory.pop("provider", None)
            else:
                memory["provider"] = target
            config["memory"] = memory
        new = yaml.safe_dump(config, sort_keys=False)
    path.write_text(new, encoding="utf-8")


remove_plugin_config = remove_hybrid_age_config
