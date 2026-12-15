#!/usr/bin/env python3
"""Install and uninstall hermes-memory the way a user does, then look for leftovers.

Plan and findings: ``docs/ops/install-lifecycle.md``.

Every run uses a disposable ``HOME`` and a disposable venv. The home is seeded
with a user's own Hermes settings before anything is installed, so the checks
can tell "the installer changed my config" from "Hermes created its own files".

Scenarios (``--scenario``):

``fresh``    install -> uninstall --keep-db -> reinstall (data kept) -> uninstall
``upgrade``  install ``--previous-spec`` -> upgrade to ``--spec`` -> uninstall

Each phase compares the home, Docker and the two loopback ports against the
baseline. A difference is a *finding*. Findings listed in ``KNOWN_FINDINGS``
are reported as KNOWN and do not fail the run. The list is strict: a known
finding that no longer happens fails the run too, so a fix has to delete its
entry and the list cannot go stale.

Docker, ``hermes`` (the ``hermes-agent`` package) and network access to
GitHub, PyPI, Docker Hub, the PGDG apt mirror and Hugging Face are required.
The installer's fixed names are used (``127.0.0.1:5452``, container
``hermes-memory-postgres-installed``), so do not run this on a machine that
has a real install. ``--i-understand-this-uses-the-installed-ports`` is the
guard for that.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import yaml

INSTALLED_PORT = 5452
GRAPH_API_PORT = 7890
CONTAINER = "hermes-memory-postgres-installed"
VOLUME = "hermes-memory-installed_pgdata"
IMAGE = "hermes-memory-postgres:local"
DB = "hermes_memory_installed"

# Paths under HOME that belong to tools, not to the user or the installer.
IGNORED = (
    ".cache/pip", ".cache/pip/*", ".docker", ".docker/*",
    ".hermes/logs/*", ".hermes/profiles/*/logs/*",
    ".hermes/sessions/*", ".hermes/profiles/*/sessions/*",
)

# A user's own Hermes setup before hermes-memory arrives. Every value here must
# be back, unchanged, after a full uninstall.
SEED_CONFIG = """\
# my own Hermes settings: keep this comment
model:
  default: openrouter/example-model
memory:
  provider: holographic
  memory_enabled: true
plugins:
  enabled:
  - my-plugin
display:
  compact: true
"""
SEED_ENV = "# my keys\nOPENROUTER_API_KEY=sk-lifecycle-keep-me\nMY_OWN_SETTING=1\n"
SEED_FILE = ".hermes/memories/MEMORY.md"
SEED_FILE_TEXT = "The user's own native memory. Must survive.\n"

# By design, not a defect: --keep-db keeps the password that opens the kept volume.
KEEP_DB_ALLOWED = ("env:.hermes/.env:HERMES_PG_PASSWORD", "path:.hermes/compose",
                   # the pre-install record and the image stay with the kept database
                   "path:.hermes/hermes-librarian-preinstall.json", "docker:image:*",
                   # the librarian profile's .env holds the kept database's password
                   "path:.hermes/profiles")

# Files the Hermes gateway writes when it starts.
GATEWAY_STATE = (".hermes/gateway.pid|.hermes/gateway.lock|.hermes/gateway_state.json|.hermes/gateway-starts.log|.hermes/state.db*|.hermes/state|.hermes/kanban*|.hermes/cron/*|.hermes/platforms|.hermes/bin|.hermes/channel_directory.json")
# Upgrade scenario only: v1.6.0 installed first and already replaced
# plugins.enabled, and it saved no copy, so the original list cannot be restored.
# Fresh installs save and restore it (gate 2 fix).
LEGACY_UPGRADE_FINDINGS: dict[str, str] = {
    "config:.hermes/config.yaml:plugins.enabled":
        "installed by v1.6.0 before the pre-install plugin lists were saved; the original list is lost",
    "config:.hermes/config.yaml:memory.provider":
        "installed by v1.6.0 before the pre-install memory.provider was saved (F1 fix); "
        "uninstall falls back to built-in because the original provider was never recorded",
    "config-comments:.hermes/config.yaml":
        "v1.6.0 ran `hermes config set`, which rewrote config.yaml without its comments (F7)",
    "path:.hermes/profiles|path:.hermes/plugins|path:.hermes/run":
        "v1.6.0 created these and recorded no pre-install state, so uninstall cannot tell they "
        "were not the user's (F5)",
    "docker:image:" + IMAGE:
        "v1.6.0 built the image and recorded no pre-install state, so uninstall keeps it (F5)",
    "path:.cache/huggingface":
        "v1.6.0 downloaded the model through ~/.cache/huggingface (F9)",
    "path:" + GATEWAY_STATE.replace("|", "|path:"):
        "the v1.6.0 install ran `hermes gateway restart` and started a gateway, which wrote its "
        "state under ~/.hermes (F10); the new installer does not start one, but files left by "
        "v1.6.0 stay",
}
# Known findings that only appear when verify passes and the gateway restart runs.
NEEDS_VERIFY = frozenset({"path:.cache/huggingface", "path:" + GATEWAY_STATE.replace("|", "|path:")})

# Known defects found by this harness on v1.7.0. Each needs a fix; the fix
# deletes its entry. Patterns are fnmatch globs over finding ids.
KNOWN_FINDINGS: dict[str, str] = {
    # Empty: F1-F10 are fixed for fresh installs. Add an entry, with its reason,
    # only for a defect that is tracked and not fixed yet.
}


# --------------------------------------------------------------------------- pure

def _ignored(rel: str) -> bool:
    return any(fnmatch.fnmatch(rel, pattern) for pattern in IGNORED)


def snapshot_home(home: Path) -> dict[str, str]:
    """Relative path -> sha256 for files, ``"<dir>"`` for directories. Symlinks by target."""
    snap: dict[str, str] = {}
    for root, dirs, files in os.walk(home):
        for name in dirs + files:
            path = Path(root) / name
            rel = path.relative_to(home).as_posix()
            if _ignored(rel):
                continue
            if path.is_symlink():
                snap[rel] = "<link>" + os.readlink(path)
            elif path.is_dir():
                snap[rel] = "<dir>"
            elif path.is_file():
                snap[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snap


def top_level(paths: set[str]) -> set[str]:
    """Drop every path whose parent is also in ``paths``: report a new tree once."""
    return {p for p in paths if p.rpartition("/")[0] not in paths}


def flatten(value: object, prefix: str = "") -> dict[str, object]:
    """Dotted key -> leaf. Lists and scalars are leaves."""
    if isinstance(value, dict):
        out: dict[str, object] = {}
        for key, child in value.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            out.update(flatten(child, name))
        return out if out or not prefix else {prefix: {}}
    return {prefix: value}


def config_findings(rel: str, before: str | None, after: str | None) -> set[str]:
    """Semantic YAML differences, reported at the top-level key that changed."""
    if before == after:
        return set()
    old = yaml.safe_load(before or "") or {}
    new = yaml.safe_load(after or "") or {}
    findings: set[str] = set()
    flat_old, flat_new = flatten(old), flatten(new)
    for key in set(flat_old) | set(flat_new):
        if key.startswith("_config_version"):
            continue  # Hermes's own schema stamp
        if flat_old.get(key, KeyError) != flat_new.get(key, KeyError):
            # Report a key the user never had at its first segment, a changed one in full.
            top = key.split(".")[0]
            findings.add(f"config:{rel}:{key if top in old else top}")
    old_comments = [line for line in (before or "").splitlines() if line.lstrip().startswith("#")]
    new_comments = [line for line in (after or "").splitlines() if line.lstrip().startswith("#")]
    if old_comments != new_comments:
        findings.add(f"config-comments:{rel}")
    return findings


def parse_env(text: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def env_findings(rel: str, before: str | None, after: str | None) -> set[str]:
    old, new = parse_env(before), parse_env(after)
    findings = {f"env:{rel}:{key}" for key in set(old) | set(new) if old.get(key) != new.get(key)}
    old_comments = [line for line in (before or "").splitlines() if line.lstrip().startswith("#")]
    new_comments = [line for line in (after or "").splitlines() if line.lstrip().startswith("#")]
    if old_comments != new_comments:
        findings.add(f"env-comments:{rel}")
    return findings


def home_findings(before: dict[str, str], after: dict[str, str],
                  read_before: dict[str, str], read_after: dict[str, str]) -> set[str]:
    """Everything about HOME that differs from the baseline.

    ``read_*`` hold the text of config and env files so their changes are
    reported by key rather than by hash.
    """
    findings: set[str] = set()
    added = {p for p in after if p not in before}
    removed = {p for p in before if p not in after}
    for path in top_level(added):
        findings.add(f"path:{path}")
    for path in top_level(removed):
        findings.add(f"removed:{path}")
    for path in (p for p in before if p in after and before[p] != after[p]):
        if path.endswith("config.yaml"):
            findings |= config_findings(path, read_before.get(path), read_after.get(path))
        elif path.endswith(".env"):
            findings |= env_findings(path, read_before.get(path), read_after.get(path))
        else:
            findings.add(f"changed:{path}")
    return findings


def matches(finding: str, pattern: str) -> bool:
    """fnmatch against a pattern; ``|`` separates alternatives of one known finding."""
    return any(fnmatch.fnmatch(finding, alt) for alt in pattern.split("|"))


@dataclass
class Verdict:
    unexpected: set[str] = field(default_factory=set)
    known: dict[str, str] = field(default_factory=dict)
    fixed: set[str] = field(default_factory=set)

    @property
    def ok(self) -> bool:
        return not self.unexpected and not self.fixed


def classify(findings: set[str], known: dict[str, str], *, seen_known: set[str],
             allowed: tuple[str, ...] = ()) -> Verdict:
    """Split findings into unexpected and known. Records which known patterns fired."""
    verdict = Verdict()
    for finding in findings:
        if any(fnmatch.fnmatch(finding, pattern) for pattern in allowed):
            continue
        match = next((p for p in known if matches(finding, p)), None)
        if match is None:
            verdict.unexpected.add(finding)
        else:
            verdict.known[finding] = known[match]
            seen_known.add(match)
    return verdict


def stale_known(known: dict[str, str], seen_known: set[str],
                skip: frozenset[str] = frozenset()) -> set[str]:
    """Known patterns that never fired in the whole run: fixed, so delete the entry.

    ``skip`` holds entries that only happen when verify passes (a run with
    ``--no-expect-verify`` cannot see them, so it cannot call them fixed).
    """
    return set(known) - seen_known - set(skip)


# ----------------------------------------------------------------------- effects

def port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1.0)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def docker_exists(kind: str, name: str) -> bool:
    return subprocess.run(["docker", kind, "inspect", name], capture_output=True).returncode == 0


class Run:
    def __init__(self, root: Path, *, keep_logs: Path | None) -> None:
        self.root = root
        self.home = root / "home"
        self.venv = root / "venv"
        self.logs = keep_logs
        self.failures: list[str] = []
        self.seen_known: set[str] = set()
        self.baseline: dict[str, str] = {}
        self.baseline_text: dict[str, str] = {}
        self.step_no = 0
        self.expect_verify = True

    # environment the user's shell would have: venv on PATH, nothing inherited
    def env(self) -> dict[str, str]:
        env = {
            "PATH": os.pathsep.join([str(self.venv / "bin"), "/usr/local/bin", "/usr/bin", "/bin"]),
            "HOME": str(self.home), "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        }
        for key in ("DOCKER_HOST", "XDG_RUNTIME_DIR", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
                    "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
                    "PIP_CERT", "PIP_INDEX_URL"):
            if key in os.environ:
                env[key] = os.environ[key]
        return env

    def check(self, label: str, ok: bool) -> bool:
        print(f"{'PASS' if ok else 'FAIL'} {label}", flush=True)
        if not ok:
            self.failures.append(label)
        return ok

    def sh(self, label: str, argv: list[str], *, timeout: int = 1800) -> subprocess.CompletedProcess:
        self.step_no += 1
        print(f"RUN  {label}", flush=True)
        result = subprocess.run(argv, env=self.env(), cwd=self.root, capture_output=True,
                                text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        if self.logs is not None:
            slug = "".join(c if c.isalnum() else "-" for c in label.lower()).strip("-")
            (self.logs / f"{self.step_no:02d}-{slug}.log").write_text(
                f"$ {' '.join(argv)}\nexit {result.returncode}\n{result.stdout}\n--- stderr ---\n{result.stderr}\n",
                encoding="utf-8")
        print(f"     exit {result.returncode}", flush=True)
        return result

    def bin(self, name: str) -> str:
        return str(self.venv / "bin" / name)

    def cli(self, name: str) -> str:
        """hermes-librarian-<name> since v1.8.0; the pre-rename release only has hermes-memory-<name>."""
        new = self.venv / "bin" / f"hermes-librarian-{name}"
        return str(new if new.exists() else self.venv / "bin" / f"hermes-memory-{name}")

    def read_texts(self) -> dict[str, str]:
        texts = {}
        for rel in snapshot_home(self.home):
            if rel.endswith(("config.yaml", ".env")) and (self.home / rel).is_file():
                texts[rel] = (self.home / rel).read_text(encoding="utf-8")
        return texts

    # ---------------------------------------------------------------- phases
    def seed(self, hermes_spec: str, first_spec: str) -> None:
        self.sh("create venv", [sys.executable, "-m", "venv", str(self.venv)])
        result = self.sh("pip install hermes-agent + hermes-memory",
                         [self.bin("python"), "-m", "pip", "install", hermes_spec, first_spec])
        if not self.check("pip install exit 0", result.returncode == 0):
            raise SystemExit(self.report())
        (self.home / ".hermes").mkdir(parents=True)
        (self.home / ".hermes" / "config.yaml").write_text(SEED_CONFIG, encoding="utf-8")
        (self.home / ".hermes" / ".env").write_text(SEED_ENV, encoding="utf-8")
        # Let Hermes create its own home files first: a user already has them.
        self.sh("hermes initialises its home", [self.bin("hermes"), "memory", "status"], timeout=300)
        (self.home / SEED_FILE).parent.mkdir(parents=True, exist_ok=True)
        (self.home / SEED_FILE).write_text(SEED_FILE_TEXT, encoding="utf-8")
        self.baseline = snapshot_home(self.home)
        # An image that was already here (a development stack) is not ours to remove.
        self.image_before = docker_exists("image", IMAGE)
        self.baseline_text = self.read_texts()
        self.check("baseline: no installed container or volume",
                   not docker_exists("container", CONTAINER) and not docker_exists("volume", VOLUME))
        self.check("baseline: ports 5452 and 7890 free",
                   not port_open(INSTALLED_PORT) and not port_open(GRAPH_API_PORT))

    def install(self, label: str, *, expect_verify: bool) -> None:
        result = self.sh(label, [self.cli("install"), "--yes"])
        if expect_verify:
            self.check(f"{label}: exit 0 (verify PASS)", result.returncode == 0)
        else:
            self.check(f"{label}: reached verify", "Running hermes-librarian-verify" in result.stdout
                       or "Running hermes-memory-verify" in result.stdout)
        hermes = self.home / ".hermes"
        self.check(f"{label}: plugin copied", (hermes / "plugins" / "hermes-librarian").is_dir()
                   or (hermes / "plugins" / "hybrid-age").is_dir())
        self.check(f"{label}: install record written", (hermes / "hermes-librarian-install.json").is_file()
                   or (hermes / "hermes-memory-install.json").is_file())
        self.check(f"{label}: database on 127.0.0.1:{INSTALLED_PORT}", port_open(INSTALLED_PORT))
        self.check(f"{label}: graph API on 127.0.0.1:{GRAPH_API_PORT}", port_open(GRAPH_API_PORT))
        status = self.sh(f"{label}: hermes memory status", [self.bin("hermes"), "memory", "status"], timeout=300)
        installed_new = (hermes / "plugins" / "hermes-librarian").is_dir()
        if installed_new:
            self.check(f"{label}: Hermes reports hermes-librarian as the provider",
                       "hermes-librarian" in status.stdout)
        else:
            self.check(f"{label}: Hermes reports hybrid-age as the provider",
                       "Provider:  hybrid-age" in status.stdout or "hybrid-age" in status.stdout and "active" in status.stdout)
        record = hermes / "hermes-librarian-install.json"
        if not record.is_file():
            record = hermes / "hermes-memory-install.json"
        if record.is_file():
            text = record.read_text(encoding="utf-8")
            pw = parse_env((hermes / ".env").read_text(encoding="utf-8")).get("HERMES_PG_PASSWORD", "")
            self.check(f"{label}: install record holds no password", not pw or pw not in text)

    def psql(self, sql: str) -> subprocess.CompletedProcess:
        return subprocess.run(["docker", "exec", CONTAINER, "psql", "-U", "hermes", "-d", DB,
                               "-tAc", sql], capture_output=True, text=True)

    def uninstall(self, label: str, *, keep_db: bool) -> None:
        argv = [self.cli("uninstall"), "--force"] + (["--keep-db"] if keep_db else [])
        result = self.sh(label, argv, timeout=600)
        self.check(f"{label}: exit 0", result.returncode == 0)
        self.check(f"{label}: container removed", not docker_exists("container", CONTAINER))
        self.check(f"{label}: volume {'kept' if keep_db else 'removed'}",
                   docker_exists("volume", VOLUME) == keep_db)
        self.check(f"{label}: port {INSTALLED_PORT} closed", not port_open(INSTALLED_PORT))
        self.check(f"{label}: port {GRAPH_API_PORT} closed", not port_open(GRAPH_API_PORT))
        self.check(f"{label}: user's own memory file untouched",
                   (self.home / SEED_FILE).is_file()
                   and (self.home / SEED_FILE).read_text(encoding="utf-8") == SEED_FILE_TEXT)
        findings = home_findings(self.baseline, snapshot_home(self.home),
                                 self.baseline_text, self.read_texts())
        if docker_exists("image", IMAGE) and not self.image_before:
            findings.add(f"docker:image:{IMAGE}")
        known = dict(KNOWN_FINDINGS)
        if getattr(self, "scenario", "fresh") == "upgrade":
            known.update(LEGACY_UPGRADE_FINDINGS)
        verdict = classify(findings, known, seen_known=self.seen_known,
                           allowed=KEEP_DB_ALLOWED if keep_db else ())
        for finding, why in sorted(verdict.known.items()):
            print(f"KNOWN {label}: {finding} ({why})")
        for finding in sorted(verdict.unexpected):
            print(f"FAIL {label}: leftover or change {finding}")
        self.check(f"{label}: nothing unexpected left behind", not verdict.unexpected)

    def report(self) -> int:
        known = dict(KNOWN_FINDINGS)
        if getattr(self, "scenario", "fresh") == "upgrade":
            known.update(LEGACY_UPGRADE_FINDINGS)
        skip = set() if self.expect_verify else set(NEEDS_VERIFY)
        if getattr(self, "image_before", False):
            skip.add("docker:image:" + IMAGE)
        stale = stale_known(known, self.seen_known, skip=frozenset(skip))
        for pattern in sorted(stale):
            print(f"FAIL known finding no longer happens; delete it from KNOWN_FINDINGS: {pattern}")
        if self.failures or stale:
            print(f"FAIL lifecycle: {len(self.failures)} check(s) failed, {len(stale)} stale known finding(s)")
            return 1
        print("PASS lifecycle")
        return 0


def cleanup(run: Run) -> None:
    """Remove only what this run could have created, by the installer's fixed names."""
    if (run.home / ".hermes" / "gateway.pid").exists():
        run.sh("cleanup: stop the Hermes gateway the install started",
               [run.bin("hermes"), "gateway", "stop"], timeout=120)
    if any((run.home / ".hermes" / name).exists()
           for name in ("hermes-librarian-install.json", "hermes-memory-install.json")):
        run.sh("cleanup: uninstall --force", [run.cli("uninstall"), "--force"], timeout=600)
    for kind, name in (("container", CONTAINER), ("volume", VOLUME)):
        if docker_exists(kind, name):
            cmd = ["docker", "rm", "-f", name] if kind == "container" else ["docker", "volume", "rm", name]
            subprocess.run(cmd, capture_output=True)


def scenario_fresh(run: Run, args: argparse.Namespace) -> None:
    run.seed(args.hermes_agent_spec, args.spec)
    run.install("install", expect_verify=args.expect_verify)
    marker = run.psql("CREATE TABLE IF NOT EXISTS lifecycle_marker(v text); "
                      "INSERT INTO lifecycle_marker VALUES ('kept');")
    run.check("write a marker row", marker.returncode == 0)
    run.uninstall("uninstall --keep-db", keep_db=True)
    run.install("reinstall over the kept database", expect_verify=args.expect_verify)
    kept = run.psql("SELECT v FROM lifecycle_marker;")
    run.check("reinstall: marker row survived --keep-db", kept.stdout.strip() == "kept")
    run.uninstall("uninstall (full)", keep_db=False)


def read_stamp_sha(home: Path) -> str | None:
    for plugin, name in (("hermes-librarian", ".hermes-librarian-version"),
                         ("hybrid-age", ".hermes-memory-version")):
        stamp = home / ".hermes" / "plugins" / plugin / name
        if stamp.is_file():
            break
    else:
        return None
    fields = dict(line.split("=", 1) for line in stamp.read_text(encoding="utf-8").splitlines() if "=" in line)
    return fields.get("sha")


def scenario_upgrade(run: Run, args: argparse.Namespace) -> None:
    run.seed(args.hermes_agent_spec, args.previous_spec)
    run.install("install previous release", expect_verify=args.expect_verify)
    previous_sha = read_stamp_sha(run.home)
    marker = run.psql("CREATE TABLE IF NOT EXISTS lifecycle_marker(v text); "
                      "INSERT INTO lifecycle_marker VALUES ('kept');")
    run.check("write a marker row", marker.returncode == 0)
    result = run.sh("pip install the new release", [run.bin("python"), "-m", "pip", "install", args.spec])
    run.check("pip upgrade exit 0", result.returncode == 0)
    run.install("hermes-memory-install --yes after upgrade", expect_verify=args.expect_verify)
    kept = run.psql("SELECT v FROM lifecycle_marker;")
    run.check("upgrade: marker row survived", kept.stdout.strip() == "kept")
    record = run.home / ".hermes" / "hermes-librarian-install.json"
    new_sha = read_stamp_sha(run.home)
    recorded = json.loads(record.read_text(encoding="utf-8")).get("sha") if record.is_file() else None
    run.check("upgrade: plugin stamp moved to a new build", bool(new_sha) and new_sha != previous_sha)
    run.check("upgrade: install record names the stamped build", recorded == new_sha)
    run.uninstall("uninstall (full)", keep_db=False)


def local_repo_is_full(spec: str) -> bool:
    """True when a ``git+file://<path>@<rev>`` spec names a non-shallow repository."""
    path = spec.removeprefix("git+file://").rsplit("@", 1)[0]
    result = subprocess.run(["git", "-C", path, "rev-parse", "--is-shallow-repository"],
                            capture_output=True, text=True)
    return result.returncode == 0 and result.stdout.strip() == "false"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", choices=("fresh", "upgrade"), default="fresh")
    parser.add_argument("--spec", required=True,
                        help='pip requirement for the build under test, e.g. "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.7.0"')
    parser.add_argument("--previous-spec", help="pip requirement for the release to upgrade from (upgrade scenario)")
    parser.add_argument("--hermes-agent-spec", default="hermes-agent==0.19.0")
    parser.add_argument("--no-expect-verify", dest="expect_verify", action="store_false",
                        help="accept verify FAIL (for networks that cannot reach Hugging Face)")
    parser.add_argument("--log-dir", type=Path, help="keep each step's output here (may hold disposable test secrets)")
    parser.add_argument("--i-understand-this-uses-the-installed-ports", dest="confirmed", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirmed:
        print("Refusing: this uses the real installer names and port 5452. Run it on a disposable machine "
              "with --i-understand-this-uses-the-installed-ports.", file=sys.stderr)
        return 2
    if args.scenario == "upgrade" and not args.previous_spec:
        parser.error("--scenario upgrade needs --previous-spec")
    if args.spec.startswith("git+file://") and not local_repo_is_full(args.spec):
        # pip's filtered clone of a shallow repo lazy-fetches missing objects one
        # process at a time; seen to spawn thousands of git processes.
        print("Refusing: a git+file:// spec needs a full (non-shallow) clone; "
              "run `git fetch --unshallow` or use actions/checkout with fetch-depth: 0.",
              file=sys.stderr)
        return 2
    if shutil.which("docker") is None:
        print("FAIL docker not found", file=sys.stderr)
        return 1
    if args.log_dir:
        args.log_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hm-lifecycle-") as tmp:
        run = Run(Path(tmp), keep_logs=args.log_dir)
        run.expect_verify = args.expect_verify
        run.scenario = args.scenario
        if docker_exists("container", CONTAINER) or docker_exists("volume", VOLUME):
            print("Refusing: an installed hermes-memory container or volume already exists.", file=sys.stderr)
            return 2
        try:
            (scenario_upgrade if args.scenario == "upgrade" else scenario_fresh)(run, args)
        finally:
            cleanup(run)
        return run.report()


if __name__ == "__main__":
    raise SystemExit(main())
