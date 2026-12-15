"""Small line-based edits of Hermes ``config.yaml`` that keep comments and layout.

Hermes and the pre-1.8.0 installer rewrote ``config.yaml`` with
``yaml.safe_dump``, which drops comments. The edits here touch only the lines
they must change, so a user's comments survive install, upgrade and uninstall.
Each edit is checked by parsing the result; if the parsed result is not the
expected mapping, the caller falls back to the previous behaviour.
"""

from __future__ import annotations

import re
from typing import Any, Optional

import yaml

_TOP_KEY = re.compile(r"^(?P<key>[A-Za-z_][A-Za-z0-9_.-]*):(?P<rest>.*)$")


def _load(text: str) -> Any:
    try:
        return yaml.safe_load(text) if text.strip() else {}
    except yaml.YAMLError:
        return None


def top_level_block(lines: list[str], key: str) -> Optional[tuple[int, int]]:
    """``(start, end)`` line indexes of a top-level ``key:`` block, end exclusive.

    Trailing blank lines and comments that belong to the next key stay outside.
    """
    start = None
    for i, line in enumerate(lines):
        m = _TOP_KEY.match(line)
        if m and m.group("key") == key:
            start = i
            break
    if start is None:
        return None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        line = lines[j]
        if line.strip() and not line.startswith((" ", "\t")) and not line.lstrip().startswith("#"):
            end = j
            break
        if line.startswith("#"):
            end = j
            break
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return start, end


def _split(text: str) -> list[str]:
    return text.splitlines()


def _join(lines: list[str], original: str) -> str:
    out = "\n".join(lines)
    if original.endswith("\n") or not original:
        out += "\n"
    return out


def set_memory_provider(text: str, provider: str, *, only_if_in: Optional[set[str]] = None) -> str:
    """Set ``memory.provider``. With ``only_if_in``, change it only when the current value is in that set."""
    lines = _split(text)
    span = top_level_block(lines, "memory")
    if span is None:
        # ``memory:`` may be written inline, e.g. ``memory: {provider: x}``; fall back.
        doc = _load(text)
        if not isinstance(doc, dict):
            return text
        memory = doc.get("memory")
        if isinstance(memory, dict) and only_if_in is not None and memory.get("provider") not in only_if_in:
            return text
        if only_if_in is not None and not isinstance(memory, dict):
            return text
        doc["memory"] = dict(memory) if isinstance(memory, dict) else {}
        doc["memory"]["provider"] = provider
        return yaml.safe_dump(doc, sort_keys=False)
    start, end = span
    header_rest = _TOP_KEY.match(lines[start]).group("rest").strip()
    if header_rest and not header_rest.startswith("#"):
        doc = _load(text)
        if isinstance(doc, dict):
            memory = doc.get("memory")
            if isinstance(memory, dict):
                if only_if_in is not None and memory.get("provider") not in only_if_in:
                    return text
                memory["provider"] = provider
                return yaml.safe_dump(doc, sort_keys=False)
        return text
    for i in range(start + 1, end):
        m = re.match(r"^(?P<indent>\s+)provider:(?P<value>[^#]*?)(?P<comment>\s+#.*)?$", lines[i])
        if m:
            current = m.group("value").strip().strip("'\"")
            if only_if_in is not None and current not in only_if_in:
                return text
            lines[i] = f"{m.group('indent')}provider: {provider}{m.group('comment') or ''}"
            return _join(lines, text)
    if only_if_in is not None:
        return text
    indent = "  "
    for i in range(start + 1, end):
        if lines[i].strip():
            indent = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
            break
    lines.insert(start + 1, f"{indent}provider: {provider}")
    return _join(lines, text)


def get_memory_provider(text: str) -> Optional[str]:
    doc = _load(text)
    if isinstance(doc, dict) and isinstance(doc.get("memory"), dict):
        value = doc["memory"].get("provider")
        return value if isinstance(value, str) else None
    return None


def remove_top_level_block(text: str, key: str) -> str:
    lines = _split(text)
    span = top_level_block(lines, key)
    if span is None:
        return text
    start, end = span
    del lines[start:end]
    return _join(lines, text) if lines else ""


def rename_top_level_block(text: str, old: str, new: str) -> str:
    """Rename a top-level key in place, keeping its body and comments."""
    lines = _split(text)
    span = top_level_block(lines, old)
    if span is None:
        return text
    start, _ = span
    lines[start] = new + ":" + lines[start][len(old) + 1:]
    return _join(lines, text)


def replace_top_level_block(text: str, key: str, block_lines: list[str]) -> str:
    """Replace the block ``key:`` with ``block_lines`` (or append it)."""
    lines = _split(text)
    span = top_level_block(lines, key)
    if span is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(block_lines)
    else:
        start, end = span
        lines[start:end] = block_lines
    return _join(lines, text)


def block_body_lines(text: str, key: str) -> Optional[list[str]]:
    lines = _split(text)
    span = top_level_block(lines, key)
    if span is None:
        return None
    start, end = span
    return lines[start:end]
