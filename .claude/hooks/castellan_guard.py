#!/usr/bin/env python3
"""PreToolUse guard for the Castellan MLflow Assistant (project-level Claude Code hook).

Reads the hook event on stdin. Exit code 2 blocks the tool call and returns the
message on stderr to the model. This is a guard against mistakes, not a sandbox:
full access means the model runs as the host user.
"""

from __future__ import annotations

import json
import re
import sys

RULES: list[tuple[str, str]] = [
    (r"(?<!\d)(5450|5452|5461)(?!\d)", "Postgres ports 5450, 5452 and 5461 are off limits"),
    (r"\.hermes(/|\b)", "~/.hermes is off limits"),
    (r"credential|\.credentials|auth\.json|api[_-]?key|secret|token|password|\.pgpass|id_rsa|id_ed25519",
     "credentials and secrets are off limits"),
    (r"(127\.0\.0\.1|localhost):5000(?!\d)", "port 5000 is Tokyo Eye's MLflow; only GET reads are allowed"),
    (r"git\s+push\b[^\n]*(\bmain\b|\s-f\b|--force|--delete|\s:\S)", "no push to main, force-push or remote delete"),
    (r"git\s+(merge|rebase)\b", "no merges or rebases; Ray merges"),
    (r"git\s+tag\b", "no tag changes"),
    (r"gh\s+pr\s+(merge|create|close)\b", "Ray opens and merges PRs"),
    (r"registered-models/(set-)?alias|set_registered_model_alias|delete_registered_model_alias|"
     r"castellan_mlflow_registry\.py\s+(--\S+\s+\S+\s+)*(promote|register-challenger)",
     "champion/challenger aliases move only after Ray's explicit yes"),
    (r"mlflow\s+gc\b", "permanent deletion needs Ray's yes"),
    (r"api\.openai\.com|api\.anthropic\.com|openrouter\.ai|generativelanguage\.googleapis\.com|"
     r"api-inference\.huggingface\.co", "no paid model API calls"),
    (r"longmemeval_s_cleaned\.json", "the raw dataset must not be copied or printed"),
]
READ_ONLY_5000 = re.compile(r"(curl\s+(-s\s+|-fsS\s+)?(-X\s*GET\s+)?)[^|;]*:5000")


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    tool = event.get("tool_name", "")
    text = "\n".join(strings(event.get("tool_input", {})))
    for pattern, reason in RULES:
        if re.search(pattern, text, flags=re.IGNORECASE):
            if "5000" in reason and tool == "Bash":
                cmd = event.get("tool_input", {}).get("command", "")
                writes = re.search(r"-X\s*(POST|PUT|PATCH|DELETE)|--data|\s-d\s|--upload-file|\s-T\s|"
                                   r"-XPOST", cmd, flags=re.IGNORECASE)
                if not writes and "-d" not in cmd.split():
                    continue
            print(f"Blocked by Castellan benchmark rules: {reason}.", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
