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

_TOP_KEY = re.compile(r"^(?P<q>['\"]?)(?P<key>[A-Za-z_][A-Za-z0-9_.-]*)(?P=q):(?P<rest>.*)$")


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
        # "- item" at column 0 is a block sequence under this key (PyYAML's default).
        if (line.strip() and not line.startswith((" ", "\t", "- ")) and line.strip() != "-"
                and not line.lstrip().startswith("#")):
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



def remove_memory_provider(text: str, *, only_if_in: Optional[set[str]] = None) -> str:
    """Remove the ``memory.provider`` line, keeping comments. Unusual layouts fall back to a rewrite."""
    lines = _split(text)
    span = top_level_block(lines, "memory")
    if span is not None:
        start, end = span
        header_rest = _TOP_KEY.match(lines[start]).group("rest").strip()
        if not header_rest or header_rest.startswith("#"):
            for i in range(start + 1, end):
                m = re.match(r"^(?P<indent>\s+)provider:(?P<value>[^#]*?)(?P<comment>\s+#.*)?$", lines[i])
                if m:
                    current = m.group("value").strip().strip("'\"")
                    if only_if_in is not None and current not in only_if_in:
                        return text
                    if m.group("comment"):
                        lines[i] = f"{m.group('indent')}{m.group('comment').strip()}\n"
                    else:
                        del lines[i]
                    return _join(lines, text)
            return text
    doc = _load(text)
    if isinstance(doc, dict) and isinstance(doc.get("memory"), dict):
        memory = dict(doc["memory"])
        if only_if_in is not None and memory.get("provider") not in only_if_in:
            return text
        memory.pop("provider", None)
        doc = dict(doc)
        doc["memory"] = memory
        return yaml.safe_dump(doc, sort_keys=False)
    return text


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


def _quote(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_./:@+~-]+", value) and value.lower() not in {
        "yes", "no", "true", "false", "on", "off", "null", "~",
    }:
        return value
    return "'" + value.replace("'", "''") + "'"


def set_nested_key(text: str, parent: str, child: str, value: object) -> Optional[str]:
    """Set ``parent.child`` to a list of strings, a string, or remove it (``value=None``).

    Line based, so comments elsewhere stay. Returns None when the layout is not
    a plain block mapping the edit can handle; the caller then falls back.
    """
    if "&" in text or "*" in text and re.search(r":\s+\*\S", text):
        return None
    doc = _load(text)
    if not isinstance(doc, dict):
        return None
    lines = _split(text)
    span = top_level_block(lines, parent)
    rendered: list[str]
    if isinstance(value, list):
        rendered = [f"    - {_quote(item)}" for item in value]
    child_header = None
    if span is None:
        if re.search(rf"(?m)^{re.escape(parent)}:", text):
            return None  # inline or unusual layout
        if value is None:
            return text
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"{parent}:")
        if isinstance(value, list):
            lines.append(f"  {child}:")
            lines.extend(rendered)
        else:
            lines.append(f"  {child}: {_quote(str(value))}")
        return _checked(_join(lines, text), doc, parent, child, value)
    start, end = span
    header_rest = _TOP_KEY.match(lines[start]).group("rest").strip()
    if header_rest and not header_rest.startswith("#"):
        return None
    # Find the child key inside the block.
    child_start = None
    child_indent = "  "
    for i in range(start + 1, end):
        m = re.match(rf"^(?P<indent>\s+){re.escape(child)}:(?P<rest>.*)$", lines[i])
        if m:
            child_start = i
            child_indent = m.group("indent")
            child_header = m.group("rest").strip()
            break
    body_indent = "  "
    for i in range(start + 1, end):
        if lines[i].strip() and not lines[i].lstrip().startswith("#"):
            body_indent = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
            break
    if child_start is None:
        if value is None:
            return text
        insert = end
        if isinstance(value, list):
            new_lines = [f"{body_indent}{child}:"] + [
                f"{body_indent}  - {_quote(item)}" for item in value]
        else:
            new_lines = [f"{body_indent}{child}: {_quote(str(value))}"]
        lines[insert:insert] = new_lines
        return _checked(_join(lines, text), doc, parent, child, value)
    if child_header and not child_header.startswith(("#", "[")):
        return None
    if child_header.startswith("["):
        # Inline list on the key line.
        child_end = child_start + 1
    else:
        child_end = child_start + 1
        while child_end < end:
            line = lines[child_end]
            stripped = line.strip()
            if not stripped:
                break
            indent = len(line) - len(line.lstrip())
            if stripped.startswith("#"):
                # A comment indented deeper than the key belongs to the list.
                if indent > len(child_indent):
                    child_end += 1
                    continue
                break
            if stripped.startswith("-") and indent >= len(child_indent):
                child_end += 1
                continue
            break
    if value is None:
        replacement: list[str] = []
    elif isinstance(value, list):
        if value:
            replacement = [f"{child_indent}{child}:"] + [
                f"{child_indent}  - {_quote(item)}" for item in value]
        else:
            replacement = [f"{child_indent}{child}: []"]
    else:
        replacement = [f"{child_indent}{child}: {_quote(str(value))}"]
    lines[child_start:child_end] = replacement
    # Drop an emptied parent block.
    if value is None:
        span2 = top_level_block(lines, parent)
        if span2 is not None:
            s2, e2 = span2
            if all(not line.strip() or line.lstrip().startswith("#") for line in lines[s2 + 1:e2]):
                del lines[s2:e2]
                if not any(line.strip() for line in lines):
                    # yaml.safe_dump wrote ``{}`` for an emptied document.
                    lines[:] = ["{}"]
    return _checked(_join(lines, text), doc, parent, child, value)


def _checked(new: str, doc: dict, parent: str, child: str, value: object) -> Optional[str]:
    parsed = _load(new)
    if not isinstance(parsed, dict):
        return None
    expected = yaml.safe_load(yaml.safe_dump(doc)) or {}
    block = dict(expected.get(parent) or {}) if isinstance(expected.get(parent) or {}, dict) else None
    if block is None:
        return None
    if value is None:
        block.pop(child, None)
    else:
        block[child] = value
    if block:
        expected[parent] = block
    else:
        expected.pop(parent, None)
    return new if parsed == expected else None


def reapply_onto(original: str, rewritten: str) -> Optional[str]:
    """Carry what a full rewrite changed back onto the original text (F7).

    Hermes's own ``memory setup`` saves ``config.yaml`` with its template, which
    drops the user's comments. This keeps the original text and replaces only
    the top-level blocks whose parsed value changed (``memory.provider`` alone
    is changed in place). Returns None when the result would not parse to
    exactly ``rewritten``; the caller then keeps the rewritten file.
    """
    before, after = _load(original), _load(rewritten)
    if before is None and all(not line.strip() or line.lstrip().startswith("#")
                              for line in original.splitlines()):
        before = {}  # comments only
    if not isinstance(before, dict) or not isinstance(after, dict):
        return None
    if before == after:
        return original
    text = original
    for key in before:
        if key not in after:
            text = remove_top_level_block(text, key)
    for key, value in after.items():
        if key in before and before[key] == value:
            continue
        old = before.get(key)
        if (key == "memory" and isinstance(old, dict) and isinstance(value, dict)
                and {k: v for k, v in old.items() if k != "provider"}
                == {k: v for k, v in value.items() if k != "provider"}
                and isinstance(value.get("provider"), str)):
            text = set_memory_provider(text, value["provider"])
            continue
        block = yaml.safe_dump({key: value}, sort_keys=False).rstrip("\n").splitlines()
        text = replace_top_level_block(text, key, block)
    return text if _load(text) == after else None
