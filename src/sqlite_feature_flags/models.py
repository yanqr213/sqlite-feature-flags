from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class FlagDefinition:
    key: str
    enabled: bool = True
    description: str = ""
    flag_type: str = "boolean"
    default_variant: str = "off"
    environment: str = "default"
    rollout_percentage: float = 0.0
    salt: str = ""
    start_at: str | None = None
    end_at: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    targets: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class EvaluationResult:
    key: str
    environment: str
    active: bool
    variant: str
    reason: str
    matched_target: str | None = None


@dataclass(slots=True)
class ExplainResult(EvaluationResult):
    details: dict[str, Any] = field(default_factory=dict)

