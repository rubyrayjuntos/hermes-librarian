"""Old names from before v1.8.0 (``hybrid-age`` / ``HYBRID_AGE_*`` / ``hybrid_age:``).

The product is The Hermes Librarian. Installs made before v1.8.0 used the
provider id ``hybrid-age``, the environment prefix ``HYBRID_AGE_`` and the
config block ``hybrid_age:``. Those keep working: every read of a
``HERMES_LIBRARIAN_*`` variable falls back to the matching ``HYBRID_AGE_*``
variable, and the ``hybrid_age:`` block is still read. Each old name logs one
deprecation warning per process, naming the variable only, never its value.
"""

from __future__ import annotations

import logging
import os
from typing import Mapping, MutableMapping, Optional

logger = logging.getLogger("hermes_librarian.legacy_names")

NEW_PREFIX = "HERMES_LIBRARIAN_"
OLD_PREFIX = "HYBRID_AGE_"
PROVIDER_ID = "hermes-librarian"
LEGACY_PROVIDER_ID = "hybrid-age"
CONFIG_BLOCK = "hermes_librarian"
LEGACY_CONFIG_BLOCK = "hybrid_age"

_warned: set[str] = set()


def legacy_env_name(name: str) -> Optional[str]:
    """``HERMES_LIBRARIAN_X`` -> ``HYBRID_AGE_X``; None for any other name."""
    if name.startswith(NEW_PREFIX):
        return OLD_PREFIX + name[len(NEW_PREFIX):]
    if name.startswith(OLD_PREFIX):
        return name
    return None


def new_env_name(name: str) -> str:
    """``HYBRID_AGE_X`` -> ``HERMES_LIBRARIAN_X``; other names unchanged."""
    if name.startswith(OLD_PREFIX):
        return NEW_PREFIX + name[len(OLD_PREFIX):]
    return name


def warn_once(key: str, message: str) -> None:
    if key in _warned:
        return
    _warned.add(key)
    logger.warning(message)


def reset_warnings() -> None:
    """For tests."""
    _warned.clear()


def os.environ.get(name: str, default: Optional[str] = None,
            environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Read ``name`` (a ``HERMES_LIBRARIAN_*`` variable), falling back to its old name.

    ``name`` may also be an old ``HYBRID_AGE_*`` name, as stored in a pre-1.8.0
    ``dsn_env:`` config value; the new name is tried first either way.
    """
    env = os.environ if environ is None else environ
    new = new_env_name(name)
    old = legacy_env_name(name)
    if new in env:
        return env[new]
    if old is not None and old in env:
        if old != new:
            warn_once(
                "env:" + old,
                f"{old} is deprecated; rename it to {new}. The old name is still read.",
            )
        return env[old]
    return default


def env_present(name: str, environ: Optional[Mapping[str, str]] = None) -> bool:
    return os.environ.get(name, None, environ) is not None


def is_plugin_env_key(key: str) -> bool:
    return key.startswith(NEW_PREFIX) or key.startswith(OLD_PREFIX)


def mirror_env(environ: Optional[MutableMapping[str, str]] = None) -> None:
    """Copy old-name values to their new names in the process environment when the
    new name is unset, so older in-process readers of ``HYBRID_AGE_*`` and newer
    readers agree. Values are never logged."""
    env = os.environ if environ is None else environ
    for key in list(env.keys()):
        if key.startswith(OLD_PREFIX):
            env.setdefault(new_env_name(key), env[key])
        elif key.startswith(NEW_PREFIX):
            env.setdefault(OLD_PREFIX + key[len(NEW_PREFIX):], env[key])
