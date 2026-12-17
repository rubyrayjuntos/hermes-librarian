#!/usr/bin/env python3
"""hermes-librarian-install — First-time installation CLI.

Installs a *pinned git tree*, not the working clone:

- Plugin files come from ``git archive <ref>`` (committed snapshot).
- ``pip install`` is non-editable from that archive (not ``pip install -e .``).
- ``~/.hermes/plugins/hybrid-age/.hermes-memory-version`` records the SHA.
- Default database is ``hermes_memory_installed`` on ``127.0.0.1:5452``,
  compose project ``hermes-memory-installed`` — not the dev stack on ``:5450``.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import unquote, urlparse

from hermes_librarian.bundled import (
    BUNDLE_DIR,
    export_bundle,
    is_checkout,
    resolve_bundle_pin,
)
from castellan_hermes.install_state import (
    InstallState,
    install_state_path,
    load_install_state,
    write_install_state,
)

from .legacy_names import env_get, legacy_env_name

REPO_ROOT = Path(__file__).resolve().parents[2]
HERMES_HOME = Path.home() / ".hermes"

PLUGIN_DIRS = (
    HERMES_HOME / "plugins" / "hermes-librarian",
    HERMES_HOME / "profiles" / "librarian" / "plugins" / "hermes-librarian",
)
# Pre-1.8.0 plugin directories. An upgrade keeps them as real-copy shims.
LEGACY_PLUGIN_DIRS = (
    HERMES_HOME / "plugins" / "hybrid-age",
    HERMES_HOME / "profiles" / "librarian" / "plugins" / "hybrid-age",
)
CONFIG_PATHS = (
    HERMES_HOME / "config.yaml",
    HERMES_HOME / "profiles" / "librarian" / "config.yaml",
)
VERSION_FILENAME = ".hermes-librarian-version"
# CLI entry points: they import the package by absolute name, which fails inside the
# plugin copy when Hermes loads every module, and nothing in the provider imports them.
PLUGIN_EXCLUDED_MODULES = ("install_cli.py", "uninstall_cli.py")
PIN_FILE = "HERMES_PIN.json"  # read by hermes_build_info.py when the archive has no .git
INSTALLED_COMPOSE_PROJECT = "hermes-memory-installed"
INSTALLED_CONTAINER = "hermes-memory-postgres-installed"
INSTALLED_PORT = "5452"
INSTALLED_DB = "hermes_memory_installed"
DEV_PORT = 5450
DEV_DB = "hermes_memory"


def require_git_checkout(repo: Path) -> None:
    """Refuse wheel/site-packages invocation before any Hermes mutation."""
    guidance = (
        "install: clone-first installation requires a Git checkout. "
        "Clone hermes-memory and run hermes-memory-install from that checkout's environment."
    )
    if not (repo / ".git").exists():
        raise SystemExit(guidance)
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
        )
    except OSError:
        raise SystemExit(guidance) from None
    if result.returncode != 0 or result.stdout.strip() != "true":
        raise SystemExit(guidance)


def default_release_ref(repo: Path) -> str:
    """GitHub-tracking ref, not a working tree and not the stale v0.1.0 tag.

    Prefer ``origin/main`` so an install follows what GitHub has, not local
    dirty files. ``v0.1.0`` predates ``beam_score`` and must never be implicit.
    """
    for candidate in ("origin/main", "main"):
        check = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", f"{candidate}^{{commit}}"],
            capture_output=True,
            text=True,
        )
        if check.returncode == 0:
            return candidate
    return "HEAD"


def resolve_pin(repo: Path, ref: str) -> tuple[str, str]:
    """Return ``(ref, full_sha)`` from git. Does not read the working tree."""
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"install: cannot resolve --ref {ref!r}. Use a valid ref in a clone-first Git checkout."
        )
    return ref, result.stdout.strip()


def export_pin(repo: Path, sha: str, dest: Path) -> None:
    """Extract the committed tree at ``sha`` into ``dest`` via git archive."""
    dest.mkdir(parents=True, exist_ok=True)
    archived = subprocess.run(
        ["git", "-C", str(repo), "archive", sha],
        capture_output=True,
        check=False,
    )
    if archived.returncode != 0:
        err = archived.stderr.decode("utf-8", errors="replace")
        raise SystemExit(f"install: git archive {sha} failed: {err.strip()}")
    with tarfile.open(fileobj=io.BytesIO(archived.stdout), mode="r:") as tar:
        try:
            tar.extractall(dest, filter="data")
        except TypeError:
            tar.extractall(dest)


def write_version_stamp(plugin_dir: Path, *, sha: str, ref: str) -> Path:
    stamp = plugin_dir / VERSION_FILENAME
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    stamp.write_text(f"sha={sha}\nref={ref}\ninstalled_at={now}\n", encoding="utf-8")
    return stamp


def read_version_stamp(plugin_dir: Path) -> dict[str, str]:
    stamp = plugin_dir / VERSION_FILENAME
    if not stamp.is_file():
        return {}
    out: dict[str, str] = {}
    for line in stamp.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def _name_shim_manifest(shim: Path) -> None:
    """Keep the compatibility copy registered under its old directory name.

    Hermes keys a flat plugin by its manifest ``name:``. If the copy in
    ``plugins/hybrid-age`` declared ``hermes-librarian``, a profile whose
    ``memory.provider`` is still ``hybrid-age`` would not get the plugin's
    Python dependencies admitted and the provider could not import.
    """
    manifest = shim / "plugin.yaml"
    if not manifest.is_file():
        return
    lines = manifest.read_text(encoding="utf-8").splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith("name:"):
            ending = line[len(line.rstrip("\r\n")):]
            lines[i] = f"name: {shim.name}{ending}"
            break
    manifest.write_text("".join(lines), encoding="utf-8")


def copy_plugin_tree(src_pkg: Path, plugin_dir: Path) -> None:
    """Copy a pinned package tree. Never symlink to a clone."""
    if not src_pkg.is_dir():
        raise SystemExit(f"install: pinned tree missing {src_pkg}")
    if plugin_dir.is_symlink() or plugin_dir.is_file():
        plugin_dir.unlink()
    elif plugin_dir.exists():
        shutil.rmtree(plugin_dir)
    plugin_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        src_pkg,
        plugin_dir,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "_bundle", *PLUGIN_EXCLUDED_MODULES),
    )


def is_dev_clone_dsn(dsn: str) -> bool:
    """True when DSN is the loopback dev stack (:5450 / hermes_memory)."""
    parsed = urlparse(dsn)
    if not parsed.scheme.startswith("postgres"):
        return False
    host = (parsed.hostname or "").lower()
    if host not in {"localhost", "127.0.0.1", "::1"}:
        return False
    port = parsed.port or 5432
    db = (parsed.path or "/").rsplit("/", 1)[-1]
    return port == DEV_PORT and db == DEV_DB


def installed_dsn(password: str, *, host: str = "127.0.0.1") -> str:
    return f"postgres://hermes:{password}@{host}:{INSTALLED_PORT}/{INSTALLED_DB}"


@dataclass(frozen=True)
class DbTarget:
    """Compose project/container/port/database for one installed Postgres."""

    project: str
    container: str
    port: str
    db: str


INSTALLED_TARGET = DbTarget(INSTALLED_COMPOSE_PROJECT, INSTALLED_CONTAINER, INSTALLED_PORT, INSTALLED_DB)
RELEASE_GATE_DB_RE = re.compile(r"hermes_release_gate_[a-z0-9_]+")


def release_gate_target(dsn: str) -> DbTarget:
    """Derive a disposable Compose target from a release-gate DSN.

    Accepts only a single-host loopback URI with a ``hermes_release_gate_*``
    database on a port that is neither the dev stack nor the installed stack.
    Errors never echo the DSN.
    """
    parsed = urlparse(dsn)
    db = unquote((parsed.path or "/").lstrip("/"))
    valid = (
        parsed.scheme in {"postgres", "postgresql"}
        and (parsed.hostname or "") in {"127.0.0.1", "localhost", "::1"}
        and parsed.port is not None
        and parsed.port not in {DEV_PORT, int(INSTALLED_PORT)}
        and not parsed.query
        and not parsed.fragment
        and RELEASE_GATE_DB_RE.fullmatch(db) is not None
        and len(db) <= 63
    )
    if not valid:
        raise ValueError("release-gate target must be a loopback hermes_release_gate_* database on a non-installed port")
    project = "hermes-release-gate-" + db.removeprefix("hermes_release_gate_").replace("_", "-")
    return DbTarget(project, f"{project}-postgres", str(parsed.port), db)


def _home_is_disposable() -> bool:
    """Release-gate installs may only write under the system temp directory."""
    return HERMES_HOME.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())


def write_installed_compose(path: Path, target: DbTarget = INSTALLED_TARGET) -> None:
    """Standalone compose for the installed DB. No ``sql/init``.

    Dev compose first-boot mounts ``sql/init`` (HEAD schema). Merging that
    with ``migrate.py`` from empty ``migration_history`` reapplies V1–V11
    on top of HEAD tables: V1's ``CREATE TABLE IF NOT EXISTS`` skips the
    ``memory_chunk_nodes`` PK, then V8's ``ON CONFLICT (chunk_id, source,
    vertex_id)`` fails. Installed volumes are empty; ``migrate.py`` is the
    schema owner. Write this file into a pin export that contains ``./docker``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "services:\n"
        "  postgres:\n"
        "    build:\n"
        "      context: ./docker\n"
        "      dockerfile: Dockerfile\n"
        "    image: hermes-memory-postgres:local\n"
        f"    container_name: {target.container}\n"
        "    restart: unless-stopped\n"
        "    environment:\n"
        "      POSTGRES_USER: ${HERMES_PG_USER:-hermes}\n"
        "      POSTGRES_PASSWORD: ${HERMES_PG_PASSWORD:?set HERMES_PG_PASSWORD}\n"
        f"      POSTGRES_DB: ${{HERMES_PG_DB:-{target.db}}}\n"
        "    ports:\n"
        f'      - "127.0.0.1:{target.port}:5432"\n'
        "    volumes:\n"
        "      - pgdata:/var/lib/postgresql/data\n"
        "    healthcheck:\n"
        f'      test: ["CMD-SHELL", "pg_isready -U $${{POSTGRES_USER:-hermes}} -d $${{POSTGRES_DB:-{target.db}}}"]\n'
        "      interval: 5s\n"
        "      timeout: 5s\n"
        "      retries: 12\n"
        "      start_period: 30s\n"
        "volumes:\n"
        "  pgdata:\n"
        f"    name: {target.project}_pgdata\n",
        encoding="utf-8",
    )


def write_installed_compose_override(path: Path) -> None:
    """Backward-compatible name — writes the standalone installed compose."""
    write_installed_compose(path)


def write_hybrid_age_block(config_path: Path, embed_model: str, graph: str) -> None:
    """Write the ``hermes_librarian:`` block and ``memory.provider: hermes-librarian``.

    Line based, so the user's comments and layout stay (pre-1.8.0 rewrote the
    whole file with ``yaml.safe_dump``, which dropped comments). An existing
    block keeps any extra keys the user added; only the installer's own keys
    are set. A leftover ``hybrid_age:`` block is removed.
    """
    import yaml

    from hermes_librarian import yaml_text

    config_path.parent.mkdir(parents=True, exist_ok=True)
    text = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    owned = {
        "dsn_env": "HERMES_LIBRARIAN_DSN",
        "embed_url_env": "HERMES_LIBRARIAN_EMBED_URL",
        "embed_model": embed_model,
        "graph": graph,
    }
    defaults = {"vector_k": "12", "min_similarity": "0.58", "max_tokens": "1200"}
    body = yaml_text.block_body_lines(text, "hermes_librarian")
    if body is None:
        block = ["hermes_librarian:"] + [f"  {k}: {v}" for k, v in owned.items()] + [
            f"  {k}: {v}" for k, v in defaults.items()]
    else:
        block = [body[0]]
        seen = set()
        for line in body[1:]:
            m = re.match(r"^(\s+)([A-Za-z_][A-Za-z0-9_]*):", line)
            if m and m.group(2) in owned:
                block.append(f"{m.group(1)}{m.group(2)}: {owned[m.group(2)]}")
                seen.add(m.group(2))
            else:
                block.append(line)
                if m:
                    seen.add(m.group(2))
        for k, v in owned.items():
            if k not in seen:
                block.append(f"  {k}: {v}")
        for k, v in defaults.items():
            if k not in seen:
                block.append(f"  {k}: {v}")
    if yaml_text.top_level_block(text.splitlines(), "hybrid_age") is not None:
        text = yaml_text.remove_top_level_block(text, "hybrid_age")
    text = yaml_text.replace_top_level_block(text, "hermes_librarian", block)
    if yaml_text.top_level_block(text.splitlines(), "memory") is None:
        text = text.rstrip("\n") + ("\n" if text.strip() else "") + "memory:\n  provider: hermes-librarian\n"
    else:
        before = text
        text = yaml_text.set_memory_provider(text, "hermes-librarian")
        if yaml_text.get_memory_provider(text) != "hermes-librarian":
            text = before
    try:
        doc = yaml.safe_load(text) or {}
        ok = (isinstance(doc, dict) and isinstance(doc.get("hermes_librarian"), dict)
              and (doc.get("memory") or {}).get("provider") == "hermes-librarian")
    except yaml.YAMLError:
        ok = False
    if not ok:
        # Unusual layout (inline mappings): fall back to a full rewrite.
        doc = yaml.safe_load(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
        if not isinstance(doc, dict):
            doc = {}
        doc.pop("hybrid_age", None)
        block_dict = dict(doc.get("hermes_librarian") or {}) if isinstance(doc.get("hermes_librarian"), dict) else {}
        block_dict.update(owned)
        for k, v in (("vector_k", 12), ("min_similarity", 0.58), ("max_tokens", 1200)):
            block_dict.setdefault(k, v)
        doc["hermes_librarian"] = block_dict
        if not isinstance(doc.get("memory"), dict):
            doc["memory"] = {}
        doc["memory"]["provider"] = "hermes-librarian"
        text = yaml.safe_dump(doc, sort_keys=False)
    config_path.write_text(text, encoding="utf-8")


def get_env_files():
    return (HERMES_HOME / ".env", HERMES_HOME / "profiles" / "librarian" / ".env")


def merge_env_file(path: Path, updates: dict) -> None:
    """Read-modify-write: preserve existing keys, update only *updates*."""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, str] = {}
    order: list[str] = []
    raw_lines: list[str] = []
    if path.exists():
        raw_lines = path.read_text().splitlines()
        for line in raw_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            k = k.strip()
            if k not in existing:
                order.append(k)
            existing[k] = v.strip()
    for k, v in updates.items():
        if k not in existing:
            order.append(k)
        existing[k] = v
    out_lines: list[str] = []
    seen: set[str] = set()
    if path.exists():
        for line in raw_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                out_lines.append(line)
                continue
            if "=" in stripped:
                k = stripped.split("=", 1)[0].strip()
                if k in updates:
                    out_lines.append(f"{k}={existing[k]}")
                    seen.add(k)
                elif k in existing and k not in seen:
                    out_lines.append(f"{k}={existing[k]}")
                    seen.add(k)
                else:
                    if k not in seen:
                        out_lines.append(line)
                        seen.add(k)
            else:
                out_lines.append(line)
    for k in order:
        if k not in seen:
            out_lines.append(f"{k}={existing[k]}")
            seen.add(k)
    path.write_text("\n".join(out_lines) + "\n")
    path.chmod(0o600)


def _redact_dsn(dsn: str) -> str:
    parsed = urlparse(dsn)
    host = parsed.hostname or "?"
    port = parsed.port or "?"
    db = (parsed.path or "/").rsplit("/", 1)[-1] or "?"
    return f"{host}:{port}/{db}"


def _existing_env_value(key: str) -> str | None:
    """Process env first, then the Hermes home env files. Values are never printed."""
    value = os.environ.get(key)
    if value:
        return value
    names = [key]
    legacy = legacy_env_name(key)
    if legacy and legacy != key:
        names.append(legacy)
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
        for env_path in get_env_files():
            try:
                for line in env_path.read_text().splitlines():
                    if line.startswith(f"{name}="):
                        found = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if found:
                            return found
            except OSError:
                continue
    return None


def _existing_env_dsn() -> str | None:
    dsn = os.environ.get("HERMES_LIBRARIAN_DSN")
    if dsn:
        return dsn
    for env_path in get_env_files():
        try:
            for line in env_path.read_text().splitlines():
                if line.startswith(("HERMES_LIBRARIAN_DSN=", "HYBRID_AGE_DSN=")):
                    value = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if value:
                        return value
        except OSError:
            continue
    return None


def _retained_env_fingerprints(previous: InstallState | None) -> dict[str, str]:
    """Retain prior ownership only where a recorded file still matches its hash."""
    retained: dict[str, str] = {}
    if previous is None:
        return retained
    allowed = {str(path) for path in get_env_files()}
    for path in previous.env_paths:
        if path not in allowed or not Path(path).parent.resolve().is_relative_to(HERMES_HOME.resolve()):
            continue
        if Path(path).is_symlink():
            continue
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            continue
        values = {}
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key, value = stripped.split("=", 1)
                values[key.strip()] = value.strip()
        for key, expected in previous.owned_env_fingerprints.items():
            if key in values and hashlib.sha256(values[key].encode("utf-8")).hexdigest() == expected:
                retained[key] = expected
    return retained


def check_docker_daemon() -> tuple[bool, str]:
    """Check if the Docker daemon is accessible."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return False, "Docker executable ('docker') not found on PATH."
    try:
        res = subprocess.run(
            [docker_bin, "info"],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if res.returncode != 0:
            err = res.stderr.strip() or res.stdout.strip() or "Docker daemon returned non-zero."
            return False, err
        return True, ""
    except Exception as exc:
        return False, str(exc)


def scope_hf_home() -> None:
    """Keep the Hugging Face hub's own files (xet chunks, update stamps) beside the
    model instead of ``~/.cache/huggingface``, so uninstall removes them (F9).

    Only when the user has not chosen ``HF_HOME``, and only for this installer
    process and the children it starts (graph API, verify).
    """
    from hermes_librarian.embed import model_cache_dir

    if not os.environ.get("HF_HOME"):
        os.environ["HF_HOME"] = str(Path(model_cache_dir()) / "huggingface")


def ensure_local_embed_model(model_name: str) -> None:
    """Warm the in-process ONNX embedder (downloads ~100 MB on first run)."""
    from hermes_librarian.embed import warm_local_embedder

    scope_hf_home()
    print(f"    Warming in-process embedder '{model_name}' (ONNX; first run may download)…")
    try:
        warm_local_embedder(model_name)
        print("    Embedder ready (in-process, 768-d).")
    except Exception as exc:
        print(
            f"    WARNING: could not warm embedder: {exc}. "
            "First recall will download the model automatically.",
            file=sys.stderr,
        )


def restart_hermes_gateway(hermes_bin: str) -> None:
    """Bounce the Hermes gateway so active sessions load the new provider.

    Only when a gateway is already running (F10): ``hermes gateway restart``
    starts one when none is running, and install must not start a gateway for
    a user who never ran one.
    """
    bin_path = shutil.which(hermes_bin)
    if not bin_path:
        return
    try:
        status = subprocess.run([bin_path, "gateway", "status"], capture_output=True, text=True, timeout=15)
    except Exception:
        status = None
    text = ((status.stdout or "") + (status.stderr or "")) if status is not None else ""
    running = (status is not None and status.returncode == 0
               and "is running" in text and "not running" not in text)
    if not running:
        print("    Hermes gateway is not running; not starting one. "
              "Restart it later to load the plugin: hermes gateway restart")
        return
    try:
        res = subprocess.run([bin_path, "gateway", "restart"], capture_output=True, text=True, timeout=10)
        if res.returncode == 0:
            print("    Hermes gateway restarted.")
        else:
            print("    Hermes gateway not running (start with 'hermes gateway start').")
    except Exception:
        pass


def print_install_summary(target: DbTarget, embed_model: str) -> None:
    print(
        "\n"
        "==============================================================\n"
        "  📜 The Hermes Librarian installed successfully!\n"
        "==============================================================\n"
        "  • Plugin:         hermes-librarian (activated in Hermes)\n"
        f"  • Database:       PostgreSQL 17 + Apache AGE ({target.port}/{target.db})\n"
        f"  • Embeddings:     {embed_model} (in-process; no Ollama required)\n"
        "  • Live Inspector: http://127.0.0.1:7890/api/librarian/pane\n"
        "\n"
        "  Ready! Start a chat with 'hermes chat' to seed your first facts.\n"
        "=============================================================="
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hermes-librarian-install",
        description="Install a pinned hermes-memory tree into Hermes (not the working clone).",
    )
    parser.add_argument("--dsn", default=None, help="Postgres DSN (must not be the :5450/hermes_memory dev stack unless --reuse-dsn)")
    parser.add_argument(
        "--embed-url",
        default=None,
        help="Optional OpenAI-compatible embed URL (default: in-process fastembed; no daemon)",
    )
    parser.add_argument(
        "--embed-model",
        default=None,
        help="Embedding model stamp (default: nomic-embed-text, 768-d)",
    )
    parser.add_argument("--graph", default=None, help="AGE graph name")
    parser.add_argument(
        "--ref",
        default=None,
        help="Git ref to install (tag, branch, or SHA). Default: origin/main "
        "(GitHub), never v0.1.0. Use --ref HEAD for the local commit.",
    )
    parser.add_argument(
        "--reuse-dsn",
        action="store_true",
        help="Allow an explicit --dsn that points at the :5450/hermes_memory dev stack.",
    )
    parser.add_argument("--yes", action="store_true", help="Assume yes to all prompts")
    parser.add_argument(
        "--release-gate-target",
        action="store_true",
        help="Disposable release-gate install: --dsn must name a hermes_release_gate_* "
        "loopback database, HOME must be under the system temp directory, and the "
        "graph API daemon is not started.",
    )
    args = parser.parse_args(argv)

    target = INSTALLED_TARGET
    if args.release_gate_target:
        if not args.dsn:
            print("ERROR: --release-gate-target requires --dsn.", file=sys.stderr)
            return 2
        if not _home_is_disposable():
            print("ERROR: --release-gate-target refuses a HOME outside the system temp directory.", file=sys.stderr)
            return 2
        try:
            target = release_gate_target(args.dsn)
        except ValueError as exc:
            print(f"ERROR: {exc}; DSN withheld.", file=sys.stderr)
            return 2

    bundled = not is_checkout(REPO_ROOT)
    if bundled:
        if args.ref:
            print("ERROR: --ref applies to Git checkouts only; this package installs its own build.", file=sys.stderr)
            return 2
        ref, sha = resolve_bundle_pin(BUNDLE_DIR)
        print(f"install: bundled build ref={ref} sha={sha}")
    else:
        require_git_checkout(REPO_ROOT)
        ref = args.ref or default_release_ref(REPO_ROOT)
        ref, sha = resolve_pin(REPO_ROOT, ref)
        print(f"install: pin ref={ref} sha={sha}")

    # A pre-1.8.0 install (hybrid-age) is moved to the Hermes Librarian names
    # first, so re-running the installer upgrades it. Idempotent.
    from castellan_hermes.rename_migration import (
        format_report,
        legacy_install_present,
        legacy_plugin_dirs,
        run_migration,
    )
    legacy_dirs_before = legacy_plugin_dirs(HERMES_HOME)
    legacy_found = legacy_install_present(HERMES_HOME)
    state_path = install_state_path(HERMES_HOME)
    previous = load_install_state(state_path)
    password_updates: dict[str, str] = {}
    dsn = args.dsn
    if dsn and is_dev_clone_dsn(dsn) and not args.reuse_dsn:
        print(
            f"ERROR: refusing dev-stack DSN {_redact_dsn(dsn)}. "
            "Installed memory uses "
            f"127.0.0.1:{INSTALLED_PORT}/{INSTALLED_DB}. Pass --reuse-dsn to override.",
            file=sys.stderr,
        )
        return 2
    if not dsn:
        existing = _existing_env_dsn()
        if existing and not is_dev_clone_dsn(existing):
            dsn = existing
        elif existing and is_dev_clone_dsn(existing) and not args.reuse_dsn:
            print(
                f"install: ignoring existing HYBRID_AGE_DSN {_redact_dsn(existing)} "
                f"(dev stack). Creating {INSTALLED_PORT}/{INSTALLED_DB}."
            )

    if not dsn or "***" in (dsn or ""):
        import getpass

        # Order: process env, then the Hermes home env (kept by --keep-db), then a
        # generated password when no terminal is available, else an interactive prompt.
        pw = (_existing_env_value("HERMES_PG_PASSWORD") or "").strip()
        if not pw and (args.yes or not sys.stdin.isatty()):
            # hex: URL-safe, so it can never break the DSN (base64 can contain + / =).
            pw = secrets.token_hex(24)
            print("install: generated a database password and stored it in the Hermes env file.")
        if not pw:
            pw = getpass.getpass(
                "HERMES_PG_PASSWORD for the installed database "
                f"({INSTALLED_PORT}/{INSTALLED_DB}): "
            ).strip()
        if not pw:
            print("ERROR: a Postgres password is required.", file=sys.stderr)
            return 1
        dsn = installed_dsn(pw)
        password_updates["HERMES_PG_PASSWORD"] = pw

    def _prompt(label, default, env_name):
        if args.yes:
            return os.environ.get(env_name) or default
        return input(f"{label}: ").strip() or default

    if args.embed_url is not None:
        embed_url = args.embed_url.strip()
    elif args.yes:
        # Default install is in-process. Do not inherit a leftover Ollama URL from
        # the process environment; pass --embed-url for an HTTP override.
        embed_url = ""
    else:
        embed_url = _prompt(
            "HERMES_LIBRARIAN_EMBED_URL (empty = in-process fastembed)",
            "",
            "HERMES_LIBRARIAN_EMBED_URL",
        ).strip()
    embed_model = args.embed_model or _prompt(
        "HERMES_LIBRARIAN_EMBED_MODEL", "nomic-embed-text", "HERMES_LIBRARIAN_EMBED_MODEL"
    )
    graph = args.graph or _prompt("HERMES_LIBRARIAN_GRAPH", "hermes_knowledge", "HERMES_LIBRARIAN_GRAPH")

    updates = {
        **password_updates,
        "HERMES_LIBRARIAN_DSN": dsn,
        # Always persist: empty clears a prior Ollama/OpenAI endpoint on reinstall.
        "HERMES_LIBRARIAN_EMBED_URL": embed_url,
        "HERMES_LIBRARIAN_EMBED_MODEL": embed_model,
        "HERMES_LIBRARIAN_GRAPH": graph,
        "HERMES_LIBRARIAN_SHADOW_HMAC_KEY": (
            _existing_env_value("HERMES_LIBRARIAN_SHADOW_HMAC_KEY") or secrets.token_hex(32)
        ),
        "HERMES_LIBRARIAN_WORK_EVENT_HMAC_KEY": (
            _existing_env_value("HERMES_LIBRARIAN_WORK_EVENT_HMAC_KEY") or secrets.token_hex(32)
        ),
    }
    parsed = urlparse(dsn)
    skill_dirs = (
        HERMES_HOME / "skills" / "hermes-librarian-setup",
        HERMES_HOME / "profiles" / "librarian" / "skills" / "hermes-librarian-setup",
    )

    def prior_paths(field: str, allowed: tuple[Path, ...]) -> tuple[str, ...]:
        if previous is None:
            return ()
        allowed_paths = {str(path) for path in allowed}
        return tuple(path for path in getattr(previous, field)
                     if path in allowed_paths and Path(path).exists()
                     and Path(path).parent.resolve().is_relative_to(HERMES_HOME.resolve()))

    same_target = previous is not None and (
        previous.database_host, previous.database_port, previous.database_name, previous.database_user
    ) == (
        parsed.hostname or "localhost", parsed.port or 5432,
        unquote(parsed.path.lstrip("/")), unquote(parsed.username or "hermes"),
    )
    state = InstallState(
        sha=sha,
        ref=ref,
        compose_project=previous.compose_project if same_target else None,
        compose_container=previous.compose_container if same_target else None,
        compose_file=previous.compose_file if same_target else None,
        database_host=parsed.hostname or "localhost",
        database_port=parsed.port or 5432,
        database_name=unquote(parsed.path.lstrip("/")),
        database_user=unquote(parsed.username or "hermes"),
        plugin_dirs=prior_paths("plugin_dirs", PLUGIN_DIRS),
        skill_dirs=prior_paths("skill_dirs", skill_dirs),
        config_paths=prior_paths("config_paths", CONFIG_PATHS),
        env_paths=prior_paths("env_paths", get_env_files()),
        owned_env_fingerprints=_retained_env_fingerprints(previous),
    )
    write_install_state(state_path, state)

    def record_owned_path(field: str, path: Path) -> None:
        nonlocal state
        owned = getattr(state, field)
        if str(path) not in owned:
            state = replace(state, **{field: (*owned, str(path))})
            write_install_state(state_path, state)

    succeeded = False
    export_tmp = tempfile.TemporaryDirectory(prefix="hermes-memory-pin-")
    profile_before = None
    export = Path(export_tmp.name)
    try:
        print(f"[1/7] Preparing install files for build {sha[:12]}…")
        if bundled:
            export_bundle(export, BUNDLE_DIR)
            src_pkg = Path(__file__).resolve().parent
        else:
            export_pin(REPO_ROOT, sha, export)
            # git archive has no .git, so the build cannot read the commit. Record the
            # pinned commit for setup.py (hermes_build_info.PIN_FILE) to keep its provenance.
            (export / PIN_FILE).write_text(json.dumps({"sha": sha, "ref": ref}), encoding="utf-8")
            src_pkg = export / "src" / "hermes_librarian"
        if not src_pkg.is_dir():
            raise SystemExit(f"install: pinned tree missing {src_pkg}")
        skill_src = export / "skills" / "hermes-librarian-setup"
        # Migrate a pre-1.8.0 install only once the pinned tree is ready, so a
        # failed export leaves it untouched.
        # F1: save memory.provider before the rename migration or this install
        # changes it. A snapshot already on disk is kept.
        from castellan_hermes.plugin_lists import record_preinstall_plugins
        record_preinstall_plugins(
            HERMES_HOME, tuple(path for path in CONFIG_PATHS if path.exists()) or (CONFIG_PATHS[0],),
            installed_before=previous is not None or legacy_found,
        )
        if legacy_found:
            print("install: found a pre-1.8.0 (hybrid-age) install; moving it to the Hermes Librarian names.")
            print("install: config.yaml is backed up beside itself before it changes.")
            print(format_report(run_migration(HERMES_HOME)))
            # The record written above may have been renamed by the migration.
            state_path = install_state_path(HERMES_HOME)
            write_install_state(state_path, state)
        # Before the first change: the user's own values for keys we own, which
        # folders already existed, and whether the DB image was here (F5, F6).
        from castellan_hermes.install_state import OWNED_ENV_KEYS
        from castellan_hermes.preinstall import profile_file_hashes
        from castellan_hermes.preinstall import record as record_preinstall
        record_preinstall(HERMES_HOME, get_env_files(), OWNED_ENV_KEYS,
                          installed_before=previous is not None or legacy_found)
        profile_before = profile_file_hashes(HERMES_HOME)
        for env_path in get_env_files():
            merge_env_file(env_path, updates)
            state = replace(state, owned_env_fingerprints={
                **state.owned_env_fingerprints,
                **{key: hashlib.sha256(value.encode("utf-8")).hexdigest()
                   for key, value in updates.items()},
            })
            record_owned_path("env_paths", env_path)
            write_install_state(state_path, state)
        os.environ["HERMES_LIBRARIAN_DSN"] = dsn
        if embed_url:
            os.environ["HERMES_LIBRARIAN_EMBED_URL"] = embed_url
        else:
            # Drop an inherited override so verify / warm use in-process.
            os.environ.pop("HERMES_LIBRARIAN_EMBED_URL", None)
        os.environ.setdefault("HERMES_LIBRARIAN_EMBED_MODEL", embed_model)
        os.environ.setdefault("HERMES_LIBRARIAN_GRAPH", graph)


        print("[1b/7] Installing hermes-librarian plugin from pin (copy, not symlink)…")
        for plugin_dir in PLUGIN_DIRS:
            copy_plugin_tree(src_pkg, plugin_dir)
            record_owned_path("plugin_dirs", plugin_dir)
            stamp = write_version_stamp(plugin_dir, sha=sha, ref=ref)
            print(f"    {plugin_dir} sha={sha[:12]} stamp={stamp.name}")

        # Keep every pre-1.8.0 plugin directory as a real copy of this build
        # (never a symlink), so a config that still names hybrid-age keeps loading.
        shim_dirs = [d for d in legacy_dirs_before if d.exists() or d.is_symlink()]
        for shim in shim_dirs:
            if shim.is_symlink():
                shim.unlink()
            copy_plugin_tree(src_pkg, shim)
            _name_shim_manifest(shim)
            write_version_stamp(shim, sha=sha, ref=ref)
            print(f"    kept compatibility copy {shim} (hybrid-age shim) sha={sha[:12]}")

        print("[1c/7] Installing hermes-librarian-setup skill from pin…")
        if skill_src.is_dir():
            for skill_dir in skill_dirs:
                skill_dir.parent.mkdir(parents=True, exist_ok=True)
                if skill_dir.exists():
                    shutil.rmtree(skill_dir)
                shutil.copytree(skill_src, skill_dir)
                record_owned_path("skill_dirs", skill_dir)
                print(f"    Skill dir: {skill_dir}")
        else:
            print(f"    WARNING: {skill_src} not in pin — skip skill copy.")

        if bundled:
            print("[2/7] pip install skipped: this package is already installed from its build.")
        else:
            print("[2/7] pip install (non-editable) from pinned tree…")
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", str(export)],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                print(f"    pip install failed: {result.stderr}", file=sys.stderr)
                return 1
            print("    Package installed from pin.")

        print("[3/7] Configuring Hermes config.yaml…")
        hermes_bin = shutil.which("hermes") or "hermes"
        from castellan_hermes.plugin_lists import record_preinstall_plugins
        record_preinstall_plugins(
            HERMES_HOME, tuple(path for path in CONFIG_PATHS if path.exists()) or (CONFIG_PATHS[0],),
            installed_before=previous is not None,
        )
        # plugins.enabled / plugins.disabled are left alone. Hermes treats a plugin
        # that registers a memory provider as kind "exclusive" and loads it through
        # memory.provider, not plugins.enabled. The old ``hermes config set`` calls
        # replaced the user's lists (F4) and rewrote config.yaml without its
        # comments (F7).
        for profile_args, label in (
            ([], "default"),
            (["--profile", "librarian"], "librarian"),
        ):
            # ``memory setup`` admits the plugin's declared pip_dependencies into
            # Hermes's own runtime, then saves the selection. Setting the key directly
            # skips that step, and the provider then cannot import in the gateway.
            index = 1 if profile_args else 0
            setup_config = CONFIG_PATHS[index] if index < len(CONFIG_PATHS) else None
            before_text = (setup_config.read_text(encoding="utf-8")
                           if setup_config is not None and setup_config.is_file()
                           and not setup_config.is_symlink() else None)
            result = subprocess.run(
                [hermes_bin, *profile_args, "memory", "setup", "hermes-librarian"],
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
            )
            if result.returncode == 0 and before_text is not None and setup_config is not None:
                # Hermes saves config.yaml from its template and drops the user's
                # comments (F7). Keep the user's text and apply only what changed.
                from hermes_librarian.yaml_text import reapply_onto
                after_text = setup_config.read_text(encoding="utf-8")
                kept = reapply_onto(before_text, after_text)
                if kept is not None and kept != after_text:
                    setup_config.write_text(kept, encoding="utf-8")
            if result.returncode != 0:
                print(f"    memory setup hermes-librarian ({label}) failed: {result.stderr.strip()[:300]}", file=sys.stderr)
                return 1
            index = 1 if profile_args else 0
            if index < len(CONFIG_PATHS) and CONFIG_PATHS[index].exists():
                record_owned_path("config_paths", CONFIG_PATHS[index])
            print(f"    memory provider hermes-librarian activated ({label}), dependencies admitted")

        print("[4/7] Writing hermes_librarian block to config.yaml…")
        for config_path in CONFIG_PATHS:
            write_hybrid_age_block(config_path, embed_model, graph)
            record_owned_path("config_paths", config_path)
            print(f"    updated {config_path}")

        print(f"[5/7] Starting installed Postgres ({_redact_dsn(dsn)})…")
        compose_path = export / "docker-compose.installed.yml"
        record_path = HERMES_HOME / "compose" / f"{target.project}.yml"
        if is_dev_clone_dsn(dsn):
            print("    --reuse-dsn: not creating a new compose project.")
        elif not (export / "docker" / "Dockerfile").is_file():
            print("    WARNING: pin is missing docker/Dockerfile.")
            return 1
        else:
            docker_ok, docker_err = check_docker_daemon()
            if not docker_ok:
                print(
                    f"    ERROR: Docker daemon is not running or accessible ({docker_err}).\n"
                    "    Please start Docker (e.g. Docker Desktop or systemctl start docker) and re-run.",
                    file=sys.stderr,
                )
                return 1
            write_installed_compose(compose_path, target)
            write_installed_compose(record_path, target)
            state = replace(
                state, compose_project=target.project,
                compose_container=target.container, compose_file=str(record_path),
            )
            write_install_state(state_path, state)
            env = os.environ.copy()
            parsed = urlparse(dsn)
            if parsed.password:
                env["HERMES_PG_PASSWORD"] = parsed.password
            env["HERMES_PG_DB"] = target.db
            env["HERMES_PG_HOST_PORT"] = target.port
            result = subprocess.run(
                [
                    "docker",
                    "compose",
                    "-p",
                    target.project,
                    "-f",
                    str(compose_path),
                    "up",
                    "-d",
                    "postgres",
                ],
                capture_output=True,
                text=True,
                env=env,
            )
            if result.returncode != 0:
                print(f"    docker compose failed: {result.stderr}", file=sys.stderr)
                return 1
            print(f"    {target.container} on {target.port}/{target.db}")

            print("[5b/7] Waiting for installed PostgreSQL…")
            max_wait = 60
            waited = 0
            while waited < max_wait:
                health = subprocess.run(
                    ["docker", "inspect", "-f", "{{.State.Health.Status}}", target.container],
                    capture_output=True,
                    text=True,
                )
                if health.stdout.strip() == "healthy":
                    print("    PostgreSQL is healthy.")
                    break
                time.sleep(1)
                waited += 1
            else:
                print(f"    WARNING: {target.container} not healthy after {max_wait}s.")

            migrate = export / "scripts" / "migrate.py"
            if migrate.is_file():
                print("[5c/7] Applying pinned migrations…")
                mig = subprocess.run(
                    [sys.executable, str(migrate), "--dsn", dsn],
                    capture_output=True,
                    text=True,
                )
                print(mig.stdout)
                if mig.returncode != 0:
                    print(f"    migrate failed: {mig.stderr}", file=sys.stderr)
                    return 1

        # Database setup is done. Plugin, skill, and config come second and
        # are safe to repeat: external_dirs is not appended twice.
        from castellan_hermes.librarian_install import install_plugin_skill_config
        front_door = install_plugin_skill_config(
            home=HERMES_HOME,
            distribution=export,
            runner=subprocess.run,
        )
        if front_door != 0:
            return front_door

        if args.release_gate_target:
            print("[6/7] Graph API not started (release-gate target).")
        else:
            print("[6/7] Restarting graph API (7890)…")
            try:
                from hermes_librarian.graph_api import start_daemon, wait_ready

                scope_hf_home()
                start_daemon()
                if wait_ready(timeout=8.0):
                    print("    graph API is up and serving.")
                else:
                    print("    graph API may not be up yet. Log: /tmp/librarian_api.log")
            except Exception as exc:
                print(f"    API start failed: {exc}")

            if embed_url:
                print(f"[6b/7] Using HTTP embedder at {embed_url} (skipped in-process warm).")
            else:
                print("[6b/7] Warming in-process embedder…")
                ensure_local_embed_model(embed_model)

        print("[7/7] Running hermes-librarian-verify…")
        result = subprocess.run(
            [sys.executable, "-m", "hermes_librarian.verify"],
            capture_output=True,
            text=True,
        )
        print(result.stdout)
        if result.returncode == 0:
            print(f"Installation complete! pin={sha[:12]} dsn={_redact_dsn(dsn)} verify=PASS")
            if not args.release_gate_target:
                print("[7b/7] Restarting Hermes gateway…")
                restart_hermes_gateway(hermes_bin)
                print_install_summary(target, embed_model)
        else:
            print("Installation finished with verify: FAIL")
        print("    skipped hermes-librarian-backfill-about (ABOUT/Concept only; not C–F).")
        succeeded = result.returncode == 0
        return 0 if succeeded else 1
    finally:
        export_tmp.cleanup()
        from castellan_hermes.preinstall import remember_profile_files
        remember_profile_files(HERMES_HOME, profile_before)
        write_install_state(
            state_path, replace(state, status="complete" if succeeded else "incomplete")
        )


if __name__ == "__main__":
    raise SystemExit(main())
