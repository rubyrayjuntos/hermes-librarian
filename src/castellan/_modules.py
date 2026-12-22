"""Module declaration, doctor and payload core (#334 PR 6 stage 4).

Wholesale extraction of legacy ``module_manifest`` (declaration types,
load/validate, dependency rules), the non-eval parts of ``module_doctor``
(install/enable/doctor over an injected psycopg connection) and the
payload/count functions of ``module_view``. Excluded, host/eval-side:
eval-database connection factories (``checked_target`` /
``open_eval_database`` / ``prepare_eval_database``), the doctor CLI
``main()``, the fixture snapshot and panel presentation (core
``modules_snapshot`` therefore never fixture-forces). The eval-target
guard (``_assert_connection_is_eval``) is retained verbatim: legacy
install/doctor refuse production-named databases and production ports,
and that refusal is part of the doctor contract, not eval tooling.
``install_module`` / ``set_module_enabled`` bind in operations behind
the trusted-maintenance grants.
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

logger = logging.getLogger(__name__)
log = logger

SLOTS = ("write", "retrieval", "rank", "background")
MEMORY_TYPES = (
    "episodic",
    "semantic",
    "documentary",
    "preference",
    "procedural",
    "work",
)
CONTRACT_FIELDS = (
    "name",
    "slot",
    "enabled",
    "capability",
    "memory_types",
    "dependencies",
    "resources",
    "external_inference",
    "data_exposure",
    "lifecycle",
    "evaluation",
    "compatibility",
    "provenance",
    "table",
)
RESOURCE_FIELDS = ("ram", "vram", "cpu", "disk")
_ID = re.compile(r"^[a-z][a-z0-9-]*$")
_TABLE = re.compile(r"^[a-z_][a-z0-9_]*$")
_SCHEMA = re.compile(r"^V[1-9][0-9]*$")
_ENV = re.compile(r"^[A-Z][A-Z0-9_]*$")
_PASSWORD = re.compile(r"://[^/\s:]+:[^/\s@]+@")
_DEPENDENCY_KEYS = ("module", "package", "command", "env")


class ManifestError(Exception):
    """One or more contract violations. ``errors`` is safe to print."""

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        super().__init__("\n".join(self.errors))


@dataclass(frozen=True)
class Resources:
    ram: str
    vram: str
    cpu: str
    disk: str


@dataclass(frozen=True)
class ExternalInference:
    uses: str
    which: str


@dataclass(frozen=True)
class DataExposure:
    leaves_machine: str
    notes: str


@dataclass(frozen=True)
class Lifecycle:
    install: str
    migrate: str
    disable: str
    remove: str


@dataclass(frozen=True)
class Evaluation:
    results: str
    benefit: str
    limits: str


@dataclass(frozen=True)
class Compatibility:
    core: str
    schema: str


@dataclass(frozen=True)
class Provenance:
    rule: str
    turn_id: str = ""
    span_id: str = ""
    file_path: str = ""
    hash: str = ""


@dataclass(frozen=True)
class ModuleDeclaration:
    name: str
    slot: str
    enabled: bool
    capability: str
    memory_types: tuple[str, ...]
    dependencies: tuple[object, ...]
    resources: Resources
    external_inference: ExternalInference
    data_exposure: DataExposure
    lifecycle: Lifecycle
    evaluation: Evaluation
    compatibility: Compatibility
    provenance: Provenance
    table: str
    source: str


@dataclass(frozen=True)
class LoadedManifest:
    _modules: tuple[ModuleDeclaration, ...]

    def modules(self) -> tuple[ModuleDeclaration, ...]:
        return self._modules

    def get(self, name: str) -> ModuleDeclaration:
        for module in self._modules:
            if module.name == name:
                return module
        known = ", ".join(module.name for module in self._modules) or "(none)"
        raise ManifestError([f"no module named '{name}'. Modules in this manifest: {known}."])


def render_resource_report(module: ModuleDeclaration) -> str:
    """RAM, VRAM, CPU, disk, and what leaves the machine, copied from the manifest."""
    lines = [
        f"Module {module.name}",
        f"RAM: {module.resources.ram}",
        f"VRAM: {module.resources.vram}",
        f"CPU: {module.resources.cpu}",
        f"Disk: {module.resources.disk}",
        f"Data leaving the machine: {module.data_exposure.leaves_machine}",
    ]
    notes = module.data_exposure.notes.strip()
    if notes:
        lines.append(notes)
    return "\n".join(lines) + "\n"


def load_manifest_text(text: str, *, source: str) -> ModuleDeclaration:
    """Validate one manifest document. Raises ``ManifestError`` with every problem found."""
    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ManifestError([
            f"{source}: manifest is not valid YAML. Fix the indentation and try again."
        ]) from None
    errors: list[str] = []
    module = _validate(loaded, source, errors)
    if errors or module is None:
        raise ManifestError(errors or [f"{source}: manifest must be a mapping of the contract fields."])
    return module


def load_manifest(root: Path | None = None) -> LoadedManifest:
    """Load ``modules/*/manifest.yaml`` under ``root`` (the repo when omitted)."""
    if root is None:
        found = _discover_root()
        if found is None:
            return LoadedManifest(())
        root = found
    modules_dir = Path(root) / "modules"
    if not modules_dir.is_dir():
        return LoadedManifest(())
    paths = sorted(path for path in modules_dir.glob("*/manifest.yaml") if path.is_file())
    errors: list[str] = []
    modules: list[ModuleDeclaration] = []
    for path in paths:
        try:
            modules.append(load_manifest_text(path.read_text(encoding="utf-8"), source=str(path)))
        except ManifestError as exc:
            errors.extend(exc.errors)
    if errors:
        raise ManifestError(errors)
    names = [module.name for module in modules]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    for name in duplicates:
        errors.append(f"module name '{name}' is declared more than once. Each module id is used once.")
    known = set(names)
    for module in modules:
        for dependency in module.dependencies:
            other = _module_dependency(dependency)
            if other is None:
                continue
            if other not in known:
                errors.append(
                    f"{module.source}: module '{module.name}' depends on '{other}', "
                    "which is not in this manifest. Add that module or remove the dependency."
                )
    if errors:
        raise ManifestError(errors)
    ordered = tuple(sorted(modules, key=lambda module: module.name))
    return LoadedManifest(ordered)


def _discover_root() -> Path | None:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "modules").is_dir() and (parent / "sql" / "migrations").is_dir():
            return parent
    bundled = here.parent / "_bundle"
    if (bundled / "modules").is_dir() and (bundled / "sql" / "migrations").is_dir():
        return bundled
    return None


def _validate(loaded: object, source: str, errors: list[str]) -> ModuleDeclaration | None:
    if not isinstance(loaded, dict):
        errors.append(f"{source}: manifest must be a mapping of the contract fields.")
        return None
    for key in loaded:
        if key not in CONTRACT_FIELDS:
            allowed = ", ".join(CONTRACT_FIELDS)
            errors.append(
                f"{source}: unknown field '{key}'. Remove it. The contract fields are {allowed}."
            )
    name = _identifier(loaded.get("name"), source, "name", errors, missing=(
        f"{source}: missing field 'name'. Set a short id, such as reference."
    ))
    slot = _slot(loaded, source, errors)
    enabled = _enabled(loaded, source, errors)
    capability = _identifier(loaded.get("capability"), source, "capability", errors, missing=(
        f"{source}: missing field 'capability'. Set it to one id for what the module adds, "
        "such as reference-note."
    ))
    memory_types = _memory_types(loaded, source, errors)
    dependencies = _dependencies(loaded, source, errors)
    resources = _resources(loaded, source, errors)
    external = _external(loaded, source, errors)
    exposure = _exposure(loaded, source, errors)
    lifecycle = _lifecycle(loaded, source, errors)
    evaluation = _evaluation(loaded, source, errors)
    compatibility = _compatibility(loaded, source, errors)
    provenance = _provenance(loaded, source, errors)
    table = _table(loaded, source, errors)
    if errors or None in (
        name, slot, enabled, capability, memory_types, dependencies, resources,
        external, exposure, lifecycle, evaluation, compatibility, provenance, table,
    ):
        return None
    assert name is not None and slot is not None and enabled is not None
    assert capability is not None and memory_types is not None and dependencies is not None
    assert resources is not None and external is not None and exposure is not None
    assert lifecycle is not None and evaluation is not None and compatibility is not None
    assert provenance is not None and table is not None
    return ModuleDeclaration(
        name=name,
        slot=slot,
        enabled=enabled,
        capability=capability,
        memory_types=memory_types,
        dependencies=dependencies,
        resources=resources,
        external_inference=external,
        data_exposure=exposure,
        lifecycle=lifecycle,
        evaluation=evaluation,
        compatibility=compatibility,
        provenance=provenance,
        table=table,
        source=source,
    )


def _identifier(value: object, source: str, field: str, errors: list[str], *, missing: str) -> str | None:
    if not isinstance(value, str) or not value.strip():
        errors.append(missing)
        return None
    text = value.strip()
    if _PASSWORD.search(text):
        errors.append(
            f"{source}: {field} contains a password. "
            "Name an environment variable instead of writing the secret in the manifest."
        )
        return None
    if not _ID.fullmatch(text):
        errors.append(
            f"{source}: {field} must be a short id of lowercase letters, digits, and hyphens, "
            f"such as reference-note."
        )
        return None
    return text


def _slot(loaded: dict, source: str, errors: list[str]) -> str | None:
    if "slot" not in loaded:
        errors.append(
            f"{source}: missing field 'slot'. Set it to one of {', '.join(SLOTS)}."
        )
        return None
    value = loaded["slot"]
    if not isinstance(value, str) or value not in SLOTS:
        shown = value if isinstance(value, str) else type(value).__name__
        errors.append(
            f"{source}: slot '{shown}' is not one of {', '.join(SLOTS)}. "
            "Pick the place this module runs."
        )
        return None
    return value


def _enabled(loaded: dict, source: str, errors: list[str]) -> bool | None:
    if "enabled" not in loaded:
        errors.append(
            f"{source}: missing field 'enabled'. Set enabled: false. "
            "Modules default off until a benchmark says to turn them on."
        )
        return None
    value = loaded["enabled"]
    if type(value) is not bool:
        errors.append(
            f"{source}: enabled must be true or false, not a string. "
            "New modules set enabled: false."
        )
        return None
    return value


def _memory_types(loaded: dict, source: str, errors: list[str]) -> tuple[str, ...] | None:
    if "memory_types" not in loaded:
        errors.append(
            f"{source}: missing field 'memory_types'. List one or more of {', '.join(MEMORY_TYPES)}."
        )
        return None
    value = loaded["memory_types"]
    if not isinstance(value, list):
        errors.append(
            f"{source}: memory_types must be a list. Use one or more of {', '.join(MEMORY_TYPES)}."
        )
        return None
    if not value:
        errors.append(
            f"{source}: memory_types is empty. List one or more of {', '.join(MEMORY_TYPES)}."
        )
        return None
    bad = False
    seen: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in MEMORY_TYPES:
            shown = item if isinstance(item, str) else type(item).__name__
            errors.append(
                f"{source}: memory_types contains '{shown}', which is not one of "
                f"{', '.join(MEMORY_TYPES)}."
            )
            bad = True
            continue
        if item in seen:
            errors.append(f"{source}: memory_types lists '{item}' more than once. List it once.")
            bad = True
            continue
        seen.append(item)
    if bad:
        return None
    return tuple(seen)


def _dependencies(loaded: dict, source: str, errors: list[str]) -> tuple[object, ...] | None:
    if "dependencies" not in loaded:
        errors.append(
            f"{source}: missing field 'dependencies'. Use an empty list if the module stands alone."
        )
        return None
    value = loaded["dependencies"]
    if not isinstance(value, list):
        errors.append(f"{source}: dependencies must be a list. Use [] if the module stands alone.")
        return None
    parsed: list[object] = []
    bad = False
    for item in value:
        if isinstance(item, str):
            if not _ID.fullmatch(item):
                errors.append(
                    f"{source}: dependency '{item}' is not a module id. "
                    "Use a module id, or a mapping with module, package, command, or env."
                )
                bad = True
                continue
            parsed.append(item)
            continue
        if not isinstance(item, dict) or len(item) != 1:
            errors.append(
                f"{source}: each dependency must be a module id or one of "
                f"{', '.join(_DEPENDENCY_KEYS)}."
            )
            bad = True
            continue
        key, raw = next(iter(item.items()))
        if key not in _DEPENDENCY_KEYS:
            errors.append(
                f"{source}: dependencies entry has unknown field '{key}'. "
                "Use module, package, command, or env. Do not put a secret value in the manifest."
            )
            bad = True
            continue
        if not isinstance(raw, str) or not raw.strip() or _PASSWORD.search(raw):
            errors.append(
                f"{source}: dependencies.{key} must name a requirement, not a secret value. "
                "Name an environment variable when the requirement is a secret."
            )
            bad = True
            continue
        text = raw.strip()
        if key == "env" and not _ENV.fullmatch(text):
            errors.append(
                f"{source}: dependencies.env must be an environment variable name, "
                "such as HYBRID_AGE_EXTRACT_URL. Do not write the value."
            )
            bad = True
            continue
        if key == "module" and not _ID.fullmatch(text):
            errors.append(f"{source}: dependencies.module must be a module id.")
            bad = True
            continue
        parsed.append({key: text})
    if bad:
        return None
    return tuple(parsed)


def _resources(loaded: dict, source: str, errors: list[str]) -> Resources | None:
    block = loaded.get("resources")
    if not isinstance(block, dict):
        errors.append(
            f"{source}: resources must be a mapping with ram, vram, cpu, and disk. "
            "Write what the module needs, or the words not measured yet."
        )
        return None
    for key in block:
        if key not in RESOURCE_FIELDS:
            errors.append(
                f"{source}: resources has unknown field '{key}'. "
                f"The resource fields are {', '.join(RESOURCE_FIELDS)}."
            )
    values: dict[str, str] = {}
    missing = False
    for key in RESOURCE_FIELDS:
        raw = block.get(key)
        if not isinstance(raw, str) or not raw.strip():
            errors.append(
                f"{source}: missing field 'resources.{key}'. "
                "Write what the module needs, or the words not measured yet."
            )
            missing = True
            continue
        text = raw.strip()
        if _PASSWORD.search(text):
            errors.append(
                f"{source}: resources.{key} contains a password. "
                "Name an environment variable instead of writing the secret in the manifest."
            )
            missing = True
            continue
        values[key] = text
    if missing or len(values) != len(RESOURCE_FIELDS):
        return None
    return Resources(
        ram=values["ram"],
        vram=values["vram"],
        cpu=values["cpu"],
        disk=values["disk"],
    )


def _external(loaded: dict, source: str, errors: list[str]) -> ExternalInference | None:
    block = loaded.get("external_inference")
    if not isinstance(block, dict):
        errors.append(
            f"{source}: external_inference must be a mapping with uses and which. "
            "uses is yes or no."
        )
        return None
    for key in block:
        if key not in {"uses", "which"}:
            errors.append(
                f"{source}: external_inference has unknown field '{key}'. The fields are uses and which."
            )
    uses = _normalize_uses(block.get("uses"))
    if uses is None:
        errors.append(f"{source}: external_inference.uses must be yes or no.")
        return None
    which_raw = block.get("which")
    if not isinstance(which_raw, str) or not which_raw.strip():
        errors.append(
            f"{source}: external_inference.which must name the model or an environment variable "
            "when uses is yes, and must be none when uses is no."
        )
        return None
    which = which_raw.strip()
    if _PASSWORD.search(which):
        errors.append(
            f"{source}: external_inference.which contains a password. "
            "Name an environment variable instead of writing the secret in the manifest."
        )
        return None
    if uses == "no" and which != "none":
        errors.append(
            f"{source}: external_inference.uses is no, so which must be none. "
            "This module declares no external inference."
        )
        return None
    if uses == "yes" and which == "none":
        errors.append(
            f"{source}: external_inference.which must name the model or an environment variable "
            "when uses is yes."
        )
        return None
    return ExternalInference(uses=uses, which=which)


def _normalize_uses(value: object) -> str | None:
    if value is True or value == "yes":
        return "yes"
    if value is False or value == "no":
        return "no"
    return None


def _exposure(loaded: dict, source: str, errors: list[str]) -> DataExposure | None:
    block = loaded.get("data_exposure")
    if not isinstance(block, dict):
        errors.append(
            f"{source}: data_exposure must be a mapping. "
            "leaves_machine is none when nothing leaves, or a URL, vendor, or payload class."
        )
        return None
    for key in block:
        if key not in {"leaves_machine", "notes"}:
            errors.append(
                f"{source}: data_exposure has unknown field '{key}'. "
                "The fields are leaves_machine and notes."
            )
    leaves = block.get("leaves_machine")
    if not isinstance(leaves, str) or not leaves.strip():
        errors.append(
            f"{source}: missing field 'data_exposure.leaves_machine'. "
            "'none' is a real answer when nothing leaves the machine."
        )
        return None
    text = leaves.strip()
    if _PASSWORD.search(text):
        errors.append(
            f"{source}: data_exposure.leaves_machine contains a password. "
            "Name an environment variable instead of writing the secret in the manifest."
        )
        return None
    notes_raw = block.get("notes", "")
    if notes_raw is None:
        notes_raw = ""
    if not isinstance(notes_raw, str):
        errors.append(f"{source}: data_exposure.notes must be text.")
        return None
    if _PASSWORD.search(notes_raw):
        errors.append(
            f"{source}: data_exposure.notes contains a password. "
            "Name an environment variable instead of writing the secret in the manifest."
        )
        return None
    return DataExposure(leaves_machine=text, notes=notes_raw.strip())


def _lifecycle(loaded: dict, source: str, errors: list[str]) -> Lifecycle | None:
    block = loaded.get("lifecycle")
    if not isinstance(block, dict):
        errors.append(
            f"{source}: lifecycle must be a mapping with install, migrate, disable, and remove."
        )
        return None
    for key in block:
        if key not in {"install", "migrate", "disable", "remove"}:
            errors.append(
                f"{source}: lifecycle has unknown field '{key}'. "
                "The fields are install, migrate, disable, and remove."
            )
    values: dict[str, str] = {}
    missing = False
    for key in ("install", "disable", "remove"):
        raw = block.get(key)
        if not isinstance(raw, str) or not raw.strip():
            errors.append(
                f"{source}: lifecycle.{key} is empty. Say what this operation does for the module."
            )
            missing = True
            continue
        values[key] = raw.strip()
    migrate = block.get("migrate")
    if not isinstance(migrate, str) or not migrate.strip():
        errors.append(
            f"{source}: lifecycle.migrate is empty. Point it at a file inside the module "
            "directory, for example modules/reference/migrations/V1__reference_note.sql."
        )
        missing = True
    else:
        relative_text = migrate.strip().replace("\\", "/")
        relative = Path(relative_text)
        filename = relative.name
        in_core_chain = relative_text.startswith("sql/migrations/") or "/sql/migrations/" in relative_text
        in_module_dir = relative_text.startswith("modules/") and not in_core_chain
        named = bool(re.fullmatch(r"V[1-9][0-9]*__[A-Za-z0-9_]+\.sql", filename))
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or not relative_text.endswith(".sql")
            or not in_module_dir
            or not named
        ):
            errors.append(
                f"{source}: lifecycle.migrate must be a V<number>__<name>.sql file inside the "
                "module directory, for example modules/reference/migrations/V1__reference_note.sql. "
                "sql/migrations is the core chain and runs on every install, including when "
                "this module is off."
            )
            missing = True
        else:
            values["migrate"] = relative_text
    if missing or "migrate" not in values:
        return None
    return Lifecycle(
        install=values["install"],
        migrate=values["migrate"],
        disable=values["disable"],
        remove=values["remove"],
    )


def _evaluation(loaded: dict, source: str, errors: list[str]) -> Evaluation | None:
    block = loaded.get("evaluation")
    if not isinstance(block, dict):
        errors.append(
            f"{source}: evaluation must be a mapping with results, benefit, and limits."
        )
        return None
    for key in block:
        if key not in {"results", "benefit", "limits"}:
            errors.append(
                f"{source}: evaluation has unknown field '{key}'. "
                "The fields are results, benefit, and limits."
            )
    results = block.get("results")
    if results is None:
        results = ""
    if not isinstance(results, str):
        errors.append(
            f"{source}: evaluation.results must be empty until a run exists, "
            "or a path under docs/evals/, or an http(s) report."
        )
        return None
    results = results.strip()
    if results and not (
        results.startswith("docs/evals/")
        or results.startswith("https://")
        or results.startswith("http://")
    ):
        errors.append(
            f"{source}: evaluation.results must be empty, a path under docs/evals/, "
            "or an http(s) report."
        )
        return None
    if _PASSWORD.search(results):
        errors.append(
            f"{source}: evaluation.results contains a password. "
            "Link a report path, not a secret."
        )
        return None
    benefit = block.get("benefit")
    limits = block.get("limits")
    if not isinstance(benefit, str) or not benefit.strip():
        errors.append(
            f"{source}: evaluation.benefit is empty. Write the measured gain, "
            "or the words not measured yet."
        )
        return None
    if not isinstance(limits, str) or not limits.strip():
        errors.append(f"{source}: evaluation.limits is empty. Say what this module does not do.")
        return None
    return Evaluation(results=results, benefit=benefit.strip(), limits=limits.strip())


def _compatibility(loaded: dict, source: str, errors: list[str]) -> Compatibility | None:
    block = loaded.get("compatibility")
    if not isinstance(block, dict):
        errors.append(f"{source}: compatibility must be a mapping with core and schema.")
        return None
    for key in block:
        if key not in {"core", "schema"}:
            errors.append(
                f"{source}: compatibility has unknown field '{key}'. The fields are core and schema."
            )
    core = block.get("core")
    schema = block.get("schema")
    if isinstance(core, bool) or not isinstance(core, str) or not core.strip():
        errors.append(
            f"{source}: compatibility.core must be a quoted package version, such as \"1.0.2\"."
        )
        return None
    if not isinstance(schema, str) or not _SCHEMA.fullmatch(schema.strip()):
        errors.append(
            f"{source}: compatibility.schema must be a migration id such as V24."
        )
        return None
    return Compatibility(core=core.strip(), schema=schema.strip())


def _provenance(loaded: dict, source: str, errors: list[str]) -> Provenance | None:
    block = loaded.get("provenance")
    allowed = {"rule", "span_id", "turn_id", "file_path", "hash"}
    if not isinstance(block, dict):
        errors.append(
            f"{source}: provenance must be a mapping. provenance.rule says how a derived row "
            "points at its evidence (span id, turn id, file path, or hash)."
        )
        return None
    for key in block:
        if key not in allowed:
            errors.append(
                f"{source}: provenance has unknown field '{key}'. "
                f"The fields are {', '.join(sorted(allowed))}."
            )
    rule = block.get("rule")
    if not isinstance(rule, str) or not rule.strip():
        errors.append(
            f"{source}: missing field 'provenance.rule'. Say how a derived row points at its "
            "evidence (span id, turn id, file path, or hash)."
        )
        return None
    extras: dict[str, str] = {}
    for key in ("span_id", "turn_id", "file_path", "hash"):
        raw = block.get(key, "")
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            errors.append(f"{source}: provenance.{key} must be text.")
            return None
        extras[key] = raw.strip()
    return Provenance(rule=rule.strip(), **extras)


def _table(loaded: dict, source: str, errors: list[str]) -> str | None:
    if "table" not in loaded:
        errors.append(
            f"{source}: missing field 'table'. Name the relation the doctor checks, "
            "such as reference_note."
        )
        return None
    value = loaded["table"]
    if not isinstance(value, str) or not _TABLE.fullmatch(value):
        errors.append(
            f"{source}: table must be one lowercase SQL identifier "
            "(letters, digits, underscore), such as reference_note."
        )
        return None
    return value


def _module_dependency(dependency: object) -> str | None:
    if isinstance(dependency, str):
        return dependency
    if isinstance(dependency, dict) and "module" in dependency:
        value = dependency["module"]
        if isinstance(value, str):
            return value
    return None


# --- doctor (module_doctor, eval factories and CLI excluded) ---

FORBIDDEN_PORTS = frozenset({5450, 5452})
PRODUCTION_NAMES = frozenset({"hermes_memory", "hermes_memory_installed"})

_MODULE_SQL = re.compile(r"^V[1-9][0-9]*__[A-Za-z0-9_]+\.sql$")


def _eval_name(name: str) -> bool:
    return name.endswith("_eval") or "_eval_" in name


def _assert_connection_is_eval(connection) -> None:
    row = connection.execute("SELECT current_database(), inet_server_port()").fetchone()
    if row is None:
        raise ManifestError(["refusing a database connection that did not report its name"])
    name, port = str(row[0]), int(row[1])
    if port in FORBIDDEN_PORTS:
        raise ManifestError([f"refusing port {port}"])
    if name in PRODUCTION_NAMES or not _eval_name(name):
        raise ManifestError([
            f"refusing database {name}. "
            "The doctor and the module installer run only on a throwaway *_eval database."
        ])


def module_history_version(module: ModuleDeclaration) -> str:
    """Key stored in ``migration_history``. It is not a core ``V`` number."""
    filename = Path(module.lifecycle.migrate).name
    if not _MODULE_SQL.fullmatch(filename):
        raise ManifestError([
            f"{module.source}: lifecycle.migrate file must be named V<number>__<name>.sql "
            "inside the module directory."
        ])
    number = filename.split("__", 1)[0]
    return f"module:{module.name}:{number}"


def migration_path(module: ModuleDeclaration, repo_root: Path) -> Path:
    relative = Path(module.lifecycle.migrate)
    if relative.is_absolute() or ".." in relative.parts or relative.suffix != ".sql":
        raise ManifestError([
            f"{module.source}: lifecycle.migrate must be a relative .sql path inside the repository."
        ])
    path = (repo_root / relative).resolve()
    root = repo_root.resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ManifestError([
            f"{module.source}: lifecycle.migrate {module.lifecycle.migrate} is not a file "
            "under the repository. Point it at the module's SQL migration."
        ])
    return path


def install_module(manifest_path: Path, connection, *, repo_root: Path) -> None:
    """Apply the module migration when ``enabled`` is true.

    A module that is off is not migrated and the connection is not used.
    This does not delete conversation rows.
    """
    module = load_manifest_text(
        manifest_path.read_text(encoding="utf-8"),
        source=str(manifest_path),
    )
    if not module.enabled:
        raise ManifestError([
            f"{manifest_path}: module '{module.name}' is off. "
            "Set enabled: true, migrate, then set enabled: false to roll back. "
            "Stored conversations stay."
        ])
    _assert_connection_is_eval(connection)
    version = module_history_version(module)
    script = migration_path(module, repo_root).read_text(encoding="utf-8")
    checksum = hashlib.sha256(script.encode("utf-8")).hexdigest()
    _ensure_history(connection)
    existing = connection.execute(
        "SELECT checksum FROM migration_history WHERE version = %s",
        (version,),
    ).fetchone()
    if existing is not None and existing[0] and existing[0] != checksum:
        raise ManifestError([
            f"module '{module.name}' migration {version} is already in migration_history "
            "with a different file. Add a new V file instead of editing the applied one."
        ])
    if existing is None:
        from psycopg import ClientCursor

        with ClientCursor(connection) as cursor:
            cursor.execute(script)
        connection.execute(
            """
            INSERT INTO migration_history (version, filename, checksum, execution_time_ms)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (version) DO NOTHING
            """,
            (version, module.lifecycle.migrate, checksum, 0),
        )
    connection.commit()


def _ensure_history(connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS migration_history (
            version TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            checksum TEXT,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            execution_time_ms INTEGER NOT NULL DEFAULT 0
        )
        """
    )


def set_module_enabled(manifest_path: Path, enabled: bool) -> None:
    """Rewrite only the ``enabled`` flag. This does not touch a database."""
    if type(enabled) is not bool:
        raise ManifestError(["enabled must be true or false. New modules set enabled: false."])
    import yaml

    text = manifest_path.read_text(encoding="utf-8")
    loaded = yaml.safe_load(text)
    if not isinstance(loaded, dict):
        raise ManifestError([f"{manifest_path}: manifest must be a mapping of the contract fields."])
    loaded["enabled"] = enabled
    dumped = yaml.safe_dump(loaded, sort_keys=False)
    load_manifest_text(dumped, source=str(manifest_path))
    manifest_path.write_text(dumped, encoding="utf-8")


def conversation_count(connection) -> int:
    row = connection.execute("SELECT count(*)::bigint FROM conversations").fetchone()
    if row is None:
        raise ManifestError(["conversations count returned no row"])
    return int(row[0])


def module_migration_recorded(connection, module: ModuleDeclaration) -> bool:
    history = connection.execute("SELECT to_regclass('public.migration_history')").fetchone()
    if history is None or history[0] is None:
        return False
    row = connection.execute(
        "SELECT 1 FROM migration_history WHERE version = %s",
        (module_history_version(module),),
    ).fetchone()
    return row is not None


def doctor_lines(module: ModuleDeclaration, *, table_present: bool, expect_table: bool) -> str:
    body = render_resource_report(module).rstrip("\n")
    if expect_table and not table_present:
        return f"{body}\ndrift: module {module.name} table {module.table} is missing"
    return body


def doctor_connection(manifest: LoadedManifest, connection) -> str:
    """Quote resources. Drift means an enabled or already-migrated module lost its table.

    A module that is off and has no ``migration_history`` row is not drift when
    its table is absent. Core migrate does not create that table.
    """
    _assert_connection_is_eval(connection)
    parts: list[str] = []
    for module in manifest.modules():
        row = connection.execute(
            "SELECT to_regclass(%s)",
            (f"public.{module.table}",),
        ).fetchone()
        present = row is not None and row[0] is not None
        recorded = module_migration_recorded(connection, module)
        parts.append(doctor_lines(
            module,
            table_present=present,
            expect_table=module.enabled or recorded,
        ))
    return "\n".join(parts) + ("\n" if parts else "")


# --- payload / row counts (module_view, fixture excluded) ---

NOT_MEASURED = "not measured yet"
ROW_COUNT_SCOPE = "all owners"
RowCounter = Callable[[ModuleDeclaration], Optional[int]]


def _row_count(module: ModuleDeclaration, row_counter: RowCounter | None) -> tuple[int | None, str]:
    if not module.enabled:
        return None, "module is off"
    if row_counter is None:
        return None, NOT_MEASURED
    try:
        count = row_counter(module)
    except Exception:  # noqa: BLE001 - a broken count must not take the page down
        log.warning("module row count failed for %s", module.name, exc_info=True)
        return None, "count failed"
    if count is None:
        return None, f"drift: table {module.table} is missing"
    return int(count), "rows in the module table"


def module_payload(module: ModuleDeclaration, row_counter: RowCounter | None = None) -> dict[str, Any]:
    """Visualizer shape for one manifest module. Text fields are quoted, not rewritten."""
    row_count, note = _row_count(module, row_counter)
    return {
        "name": module.name,
        "enabled": bool(module.enabled),
        "slot": module.slot,
        "capability": module.capability,
        "table": module.table,
        "row_count": row_count,
        "row_count_scope": ROW_COUNT_SCOPE,
        "row_count_note": note,
        "resources": asdict(module.resources),
        "external_inference": asdict(module.external_inference),
        "data_exposure": asdict(module.data_exposure),
    }


def modules_snapshot(
    *,
    root: Path | None = None,
    row_counter: RowCounter | None = None,
) -> dict[str, Any]:
    """Modules from the manifest, with row counts for enabled modules.

    ``root`` is the directory holding ``modules/`` (the repo or the bundled
    wheel copy when omitted). A manifest that fails validation returns its
    errors and no modules. It never falls back to fixture numbers.
    """
    try:
        manifest = load_manifest(root)
    except ManifestError as exc:
        return {"source": "manifest", "errors": list(exc.errors), "modules": []}
    return {
        "source": "manifest",
        "errors": [],
        "modules": [module_payload(m, row_counter) for m in manifest.modules()],
    }


def module_count_sql(table: str) -> str:
    """Count query for a manifest table name. The loader already restricts names
    to ``[a-z_][a-z0-9_]*``; this re-checks before quoting the identifier."""
    if not table or not all(c.islower() or c.isdigit() or c == "_" for c in table) or table[0].isdigit():
        raise ValueError("invalid module table name")
    return f'SELECT count(*)::bigint FROM public."{table}"'


async def acount_module_rows(conn: Any, module: ModuleDeclaration) -> int | None:
    """Read-only row count on an asyncpg connection. ``None`` when the table is absent."""
    present = await conn.fetchval("SELECT to_regclass($1)", f"public.{module.table}")
    if present is None:
        return None
    value = await conn.fetchval(module_count_sql(module.table))
    return int(value or 0)


def enabled_module_panels(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Panels the UI may render: enabled modules only."""
    modules = snapshot.get("modules") or []
    return [m for m in modules if m.get("enabled")]
