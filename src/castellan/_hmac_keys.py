"""Per-install HMAC keys (PR 4a core extraction of legacy hmac_keys.py).

Adaptation: the legacy ``legacy_names.env_get`` read is inlined here
(new HERMES_LIBRARIAN_* name first, HYBRID_AGE_* fallback, one
deprecation warning per process naming the variable only) so the core
imports nothing from the legacy package. The extraction engine itself
receives key bytes (or a callable returning them) from the host; this
helper is for the host/adapter to read its environment.

Same validation everywhere a keyed hash is needed: hex, >=32 bytes;
missing or invalid means no hash is computed at all, never a silent
downgrade to an unkeyed hash of what might be a short secret.

ROTATION (Spec 5 T5.7, documented 2026-11-21): rotating
HYBRID_AGE_WORK_EVENT_HMAC_KEY makes every content_hash already stored
under the old key permanently incomparable to a freshly-computed hash
under the new one -- nothing here re-hashes historical work_event or
work_artifact rows when the env var changes. A drift/identity check
spanning a rotation is expected to "mismatch" for a reason that has
nothing to do with the underlying content actually changing. This is
inherent to a keyed hash and is not a bug to fix; an operator rotating
the key should expect old hashes to go stale, same as rotating any
other secret invalidates prior HMACs computed with it.
"""
from __future__ import annotations

import logging
import os
from typing import Mapping, Optional

logger = logging.getLogger(__name__)

_warned: set[str] = set()


def _env_get(name: str, environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
    env = os.environ if environ is None else environ
    new = name
    old = None
    if name.startswith("HERMES_LIBRARIAN_"):
        old = "HYBRID_AGE_" + name[len("HERMES_LIBRARIAN_"):]
    elif name.startswith("HYBRID_AGE_"):
        new = "HERMES_LIBRARIAN_" + name[len("HYBRID_AGE_"):]
        old = name
    if new in env:
        return env[new]
    if old is not None and old in env:
        if old != new and old not in _warned:
            _warned.add(old)
            logger.warning("%s is deprecated; rename it to %s. The old name is still read.", old, new)
        return env[old]
    return None


def _read_hex_key(env_var: str,
                  environ: Optional[Mapping[str, str]] = None) -> Optional[bytes]:
    # Fall back to the pre-1.8.0 HYBRID_AGE_* name so an install that has not
    # been upgraded keeps its content_hash key (hashes stay comparable).
    secret_hex = _env_get(env_var, environ) or ""
    try:
        secret = bytes.fromhex(secret_hex)
    except ValueError:
        secret = b""
    if len(secret) < 32:
        return None
    return secret


def work_event_hmac_key(environ: Optional[Mapping[str, str]] = None) -> Optional[bytes]:
    """Spec 5 T5.1: the per-install key for work_event.content_hash."""
    return _read_hex_key("HERMES_LIBRARIAN_WORK_EVENT_HMAC_KEY", environ)


def work_artifact_hmac_key(environ: Optional[Mapping[str, str]] = None) -> Optional[bytes]:
    """Spec 5 T5.5 (fix): the per-install key for work_artifact's file
    content_hash. Deliberately the SAME env var/key as
    work_event_hmac_key -- a repo root can hold a .env or other secret
    file, and a plain sha256 of a short secret has the identical
    brute-force problem content_hash was fixed for; reusing the same
    key means one rotation story for both, not two."""
    return _read_hex_key("HERMES_LIBRARIAN_WORK_EVENT_HMAC_KEY", environ)
