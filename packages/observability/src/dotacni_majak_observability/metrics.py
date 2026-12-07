"""Metric primitives for the operational metrics dashboard.

These types are intentionally decoupled from any specific subsystem (D1,
Workers, ingestion, search, etc.) so the dashboard can aggregate signals
from heterogeneous sources and remain testable in isolation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Protocol, TypeAlias


MetricValue: TypeAlias = float | int


class MetricType(str, Enum):
    """Categories of operational metrics tracked by the dashboard."""

    LIVENESS = "LIVENESS"
    LATENCY = "LATENCY"
    ERROR_RATE = "ERROR_RATE"
    SUCCESS_RATE = "SUCCESS_RATE"
    COUNT = "COUNT"
    GAUGE = "GAUGE"
    BUDGET_UTILIZATION = "BUDGET_UTILIZATION"
    RECORD_COUNT = "RECORD_COUNT"
    DOCUMENT_COUNT = "DOCUMENT_COUNT"


class HealthColor(str, Enum):
    """Aggregated health color, following traffic-light semantics."""

    GREEN = "GREEN"
    YELLOW = "YELLOW"
    RED = "RED"


class Severity(str, Enum):
    """Operational failure severity for detection and alerting."""

    OK = "OK"
    NOTICE = "NOTICE"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


@dataclass(frozen=True, slots=True)
class MetricSeries:
    """A single timestamped metric value with privacy-safe labels.

    Labels MUST NOT contain raw PII or secrets. The PrivacySanitizer
    enforces this invariant before series are aggregated.
    """

    name: str
    type: MetricType
    value: MetricValue
    labels: dict[str, str] = field(default_factory=dict)
    timestamp: datetime | None = None

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("metric name must not be empty")
        if self.value < 0:
            raise ValueError(f"metric value must be >= 0, got {self.value}")


@dataclass(frozen=True, slots=True)
class HealthIndicator:
    """A single subsystem health indicator embedded in the dashboard."""

    subsystem: str
    color: HealthColor
    severity: Severity
    value: float
    detail: str | None = None
    metric_count: int = 0


class MetricCollector(Protocol):
    """Protocol for a component that produces metric series."""

    def collect(self) -> tuple[MetricSeries, ...]:
        ...
