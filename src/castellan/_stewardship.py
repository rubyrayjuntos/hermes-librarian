"""Stewardship settings (CAP-038/045-047, PR 5).

Defaults preserve legacy config: decision capture off, shadow sample
rate 0.2. Key/secret material is host-supplied at open and never
generated or read from the environment by core.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class _StewardshipSettings:
    decision_log: bool = False
    shadow_enabled: bool = False
    shadow_sample_rate: float = 0.2

    def __post_init__(self) -> None:
        if not isinstance(self.decision_log, bool):
            raise ValueError("decision_log must be a bool")
        if not isinstance(self.shadow_enabled, bool):
            raise ValueError("shadow_enabled must be a bool")
        rate = float(self.shadow_sample_rate)
        if not 0.0 <= rate <= 1.0:
            raise ValueError("shadow_sample_rate must be a number from 0.0 to 1.0")
        object.__setattr__(self, "shadow_sample_rate", rate)
