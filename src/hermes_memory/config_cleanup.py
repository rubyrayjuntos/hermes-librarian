"""Remove only configuration still owned by the hybrid-age installer."""

import hashlib
from pathlib import Path

import yaml


def remove_owned_env_values(path: Path, expected: dict[str, str]) -> None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except FileNotFoundError:
        return
    kept = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            if hashlib.sha256(value.strip().encode("utf-8")).hexdigest() == expected.get(key.strip()):
                continue
        kept.append(line)
    if kept != lines:
        path.write_text("".join(kept), encoding="utf-8")


def remove_hybrid_age_config(path: Path, previous: dict | None = None) -> str | None:
    """Drop the hybrid_age block and give memory.provider back.

    ``previous`` is what ``plugin_lists.previous_provider`` saved before the first
    install. With it, a provider still set to hybrid-age goes back to exactly that
    (or the key is removed if there was none). Without it (installed by v1.7.2 or
    earlier, or the config did not exist before install) the provider falls back
    to ``built-in``. A provider the user changed after install is left alone.

    Returns ``"restored"``, ``"built-in"`` (the fallback was used) or None when
    memory.provider was not ours to change.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    config = yaml.safe_load(text)
    if config is None:
        return None
    if not isinstance(config, dict):
        raise ValueError("Config is not a mapping")
    changed = "hybrid_age" in config
    config.pop("hybrid_age", None)
    outcome = None
    memory = config.get("memory")
    if isinstance(memory, dict) and memory.get("provider") == "hybrid-age":
        memory = dict(memory)
        if previous is None:
            memory["provider"] = "built-in"
            outcome = "built-in"
        else:
            if previous.get("provider") is None:
                memory.pop("provider", None)
            else:
                memory["provider"] = previous["provider"]
            outcome = "restored"
        if memory or previous is None or previous.get("memory") is not False:
            config["memory"] = memory
        else:
            config.pop("memory", None)
        changed = True
    if changed:
        path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return outcome
