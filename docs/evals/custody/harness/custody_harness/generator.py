"""Deterministic synthetic writes for the custody protocol.

Every write has an exact UTF-8 byte length from one of the declared lanes. Text is
built from multilingual units and padded with ASCII, so a multi-byte code point is
never split and the length is exact by construction. The same seed and count always
produce the same bytes, so the fixture hash pins the workload.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

BYTE_LANES: tuple[int, int] = (256, 2048)

MULTILINGUAL_UNITS: tuple[str, ...] = (
    "Héllo wörld",
    "こんにちは世界",
    "مرحبا بالعالم",
    "Привет мир",
    "你好，世界",
    "Γειά σου κόσμε",
    "naïve façade",
    "🙂",
)

OWNER = "owner-a"
SCOPE = "notes"


def utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def payload_sha256(role: str, text: str) -> str:
    canonical = json.dumps({"role": role, "text": text}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_text(seed: str, index: int, target_bytes: int) -> str:
    """Return text of exactly target_bytes UTF-8 bytes, unique per (seed, index)."""
    if target_bytes not in BYTE_LANES:
        raise ValueError(f"target_bytes must be one of {BYTE_LANES}, got {target_bytes}")
    header = f"w{index:06d}-{seed[:8]} "
    if utf8_len(header) >= target_bytes:
        raise ValueError("header exceeds target length")
    start = int(hashlib.sha256(f"{seed}:{index}".encode()).hexdigest()[:8], 16)
    text = header
    step = 0
    while True:
        unit = MULTILINGUAL_UNITS[(start + step) % len(MULTILINGUAL_UNITS)] + " "
        if utf8_len(text + unit) > target_bytes:
            break
        text += unit
        step += 1
    text += "." * (target_bytes - utf8_len(text))
    assert utf8_len(text) == target_bytes
    return text


def generate_writes(seed: str, writes: int) -> list[dict[str, Any]]:
    """Synthetic writes split evenly between the two byte lanes, roles balanced per lane."""
    if writes <= 0 or writes % 2:
        raise ValueError("writes must be a positive even number so lanes split evenly")
    out: list[dict[str, Any]] = []
    for index in range(writes):
        lane = BYTE_LANES[index % 2]
        role = "user" if (index // 2) % 2 == 0 else "assistant"
        text = build_text(seed, index, lane)
        out.append(
            {
                "index": index,
                "owner": OWNER,
                "scope": SCOPE,
                "key": f"k-{index:06d}",
                "role": role,
                "lane_bytes": lane,
                "text": text,
                "payload_sha256": payload_sha256(role, text),
            }
        )
    return out


def fixture_sha256(seed: str, writes: int) -> str:
    """Hash of the full canonical workload. A run must report this to be comparable."""
    canonical = json.dumps(generate_writes(seed, writes), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


SUPPORTED_MAX_CODE_POINTS = 8000
"""Proposed supported input limit (manifest decision, not yet decided). Oversize input is
declined with a refusal; it is never silently clipped."""


def within_supported_input(text: str) -> bool:
    return 1 <= len(text) <= SUPPORTED_MAX_CODE_POINTS


def text_of_code_points(count: int, char: str = "é") -> str:
    """Boundary input of exactly `count` Unicode code points (multi-byte by default)."""
    if count < 0:
        raise ValueError("count must be non-negative")
    return char * count
