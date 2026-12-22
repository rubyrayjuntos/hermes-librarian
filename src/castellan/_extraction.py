"""Core extraction jobs: settings, worker, publish orchestration (PR 4a).

Extracted from the legacy extraction worker/publish/model-client/work
cluster under #310/#334. Bodies are identical modulo disclosed
adaptations: ``provider.config`` is the frozen
:class:`_ExtractionSettings`, provider attributes (store, embedder,
model callable, worker identity, HMAC key) are engine parameters,
model URL/model strings and credentials stay host-side (settings carry
configured-or-not booleans and the core receives a ``ModelFn | None``
callable), decision/diagnostic emission is diagnostics-out
(``engine.decisions``), and session-end thread bridging stays
host/adapter-side (core methods are async-native). Semantics are
legacy-exact: at-least-once delivery with lease/fence checks and
idempotent sinks -- no exactly-once claim. Private service; no public
binding in this slice.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class _ExtractionSettings:
    """Frozen extraction settings; defaults are legacy config.py defaults.

    ``extract_url_configured``/``extract_model_configured`` are
    configured-or-not booleans: URL/model strings and credentials stay
    host-side; the core needs only the enqueue/model gate decisions.
    ``work_verify_repo_roots`` is a tuple (legacy config holds a list;
    frozen settings must be hashable/immutable).
    """

    extract_mode: str = "rules_only"
    extract_model_schema: str = "json_object"
    extract_timeout_s: float = 60.0
    extract_assistant_replies: bool = False
    quantity_aggregate: bool = False
    work_capture: bool = False
    work_verify_repo_roots: tuple[str, ...] = ()
    extract_url_configured: bool = False
    extract_model_configured: bool = False

    def __post_init__(self) -> None:
        if self.extract_mode not in ("rules_only", "rules_then_model"):
            raise ValueError(
                f"invalid extract_mode {self.extract_mode!r}; "
                "expected 'rules_only' or 'rules_then_model'")
        if self.extract_model_schema not in ("json_object", "json_schema"):
            raise ValueError(
                f"invalid extract_model_schema {self.extract_model_schema!r}; "
                "expected 'json_object' or 'json_schema'")
        # Normalize a legacy-style list of repo roots to the frozen tuple.
        object.__setattr__(
            self, "work_verify_repo_roots",
            tuple(str(p) for p in self.work_verify_repo_roots))


@dataclass(frozen=True)
class JobOutcome:
    """Per-job outcome of one extraction pass (diagnostics-out).

    ``status`` is one of done | retry | failed | stale-fence | empty.
    ``empty`` means no job of that kind was claimable this pass.
    """

    kind: str
    status: str
    job_id: int | None = None
    detail: str = ""


@dataclass(frozen=True)
class ExtractionResult:
    """One ``run_once`` pass: per-kind finished counts + per-job outcomes."""

    rules: int = 0
    model: int = 0
    work: int = 0
    outcomes: tuple[JobOutcome, ...] = field(default_factory=tuple)

    @property
    def finished(self) -> int:
        return self.rules + self.model + self.work
