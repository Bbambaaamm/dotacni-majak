"""Operational dashboard: aggregates subsystem signals into a unified
health snapshot.

The dashboard is built from lightweight input dataclasses so it can
operate with data from D1 queries, in-memory repositories, or test
fixtures without a hard dependency on every subsystem package. Adapters
that convert from concrete subsystem types (UsageBudgetManager,
SourceHealthSnapshot, etc.) are provided as standalone functions.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

from .metrics import HealthColor, HealthIndicator, MetricSeries, Severity


# ---------------------------------------------------------------------------
# Input types — these mirror the shape of data already produced by existing
# subsystems but live here so the dashboard is independently testable.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SourceHealthInput:
    """One source's health, derived from SourceHealthSnapshot."""

    source_code: str
    status: str  # HEALTHY | DEGRADED | UNAVAILABLE
    records_found: int | None = None
    documents_found: int | None = None
    last_success_at: datetime | None = None
    adapter_version: str | None = None
    reasons: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class IngestionRunInput:
    """A single ingestion run summary."""

    source_code: str
    status: str  # COMPLETED | FAILED | PARTIAL_FAILED | SOURCE_UNAVAILABLE | LOCKED
    processed: int = 0
    skipped: int = 0
    gone: int = 0
    failed: int = 0
    pages: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_error: str | None = None


@dataclass(frozen=True, slots=True)
class OutboxEventInput:
    """One outbox event for backlog aggregation."""

    event_type: str
    status: str  # PENDING | PROCESSING | DELIVERED | FAILED
    dead_lettered: bool = False
    attempts: int = 0
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class NotificationInput:
    """One notification record for delivery aggregation."""

    channel: str
    status: str  # PENDING | SENT | READ | FAILED | SUPPRESSED
    notification_type: str
    created_at: datetime | None = None
    sent_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class BudgetInput:
    """One budget metric usage, derived from BudgetDecision."""

    metric: str
    used: int
    hard_limit: int
    remaining_after: int = 0
    utilization: float = 0.0
    state: str = "HEALTHY"  # HEALTHY | NOTICE | WARNING | CRITICAL | EXHAUSTED


@dataclass(frozen=True, slots=True)
class SearchQualityInput:
    """Search success/no-result counts over a time window."""

    total_queries: int = 0
    success_queries: int = 0
    no_result_queries: int = 0
    latency_ms_total: int = 0
    latency_sample_count: int = 0


# ---------------------------------------------------------------------------
# Aggregated indicators
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SourceHealthAggregate:
    """Aggregate health across all sources."""

    total: int
    healthy: int
    degraded: int
    unavailable: int
    last_success_age_minutes: float | None
    unavailable_sources: tuple[str, ...]
    degraded_sources: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class IngestionAggregate:
    """Aggregate ingestion-run metrics over a window."""

    total_runs: int
    completed: int
    failed: int
    partial_failed: int
    unavailable: int
    locked: int
    total_processed: int
    total_failed: int
    success_rate: float


@dataclass(frozen=True, slots=True)
class OutboxAggregate:
    """Aggregate outbox queue state."""

    pending: int
    processing: int
    delivered: int
    failed: int
    dead_lettered: int
    total: int


@dataclass(frozen=True, slots=True)
class NotificationAggregate:
    """Aggregate notification delivery metrics."""

    total: int
    sent: int
    failed: int
    pending: int
    delivery_rate: float
    failure_rate: float


@dataclass(frozen=True, slots=True)
class BudgetAggregate:
    """Aggregate budget utilization across all metrics."""

    total_metrics: int
    critical: int
    exhausted: int
    warning: int
    max_utilization: float
    exhausted_metrics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SearchQualityAggregate:
    """Aggregate search quality metrics."""

    total_queries: int
    success_rate: float
    no_result_rate: float
    avg_latency_ms: float


# ---------------------------------------------------------------------------
# Dashboard snapshot and builder
# ---------------------------------------------------------------------------


class _MissingData:
    """Sentinel for absent subsystem data in the snapshot."""


@dataclass(frozen=True, slots=True)
class OperationalDashboardSnapshot:
    """A complete point-in-time view of service + data health.

    Every field is either an aggregate or None (meaning the subsystem
    data was not available at snapshot time).
    """

    timestamp: datetime
    source_health: SourceHealthAggregate | None
    ingestion: IngestionAggregate | None
    outbox: OutboxAggregate | None
    notifications: NotificationAggregate | None
    budgets: BudgetAggregate | None
    search_quality: SearchQualityAggregate | None
    indicators: dict[str, HealthIndicator]
    overall_color: HealthColor
    overall_severity: Severity
    failure_count: int
    metric_series: tuple[MetricSeries, ...] = field(default_factory=tuple)

    @property
    def is_healthy(self) -> bool:
        return self.overall_color is HealthColor.GREEN

    @property
    def has_failures(self) -> bool:
        return self.failure_count > 0


class DashboardBuilder:
    """Builds an :class:`OperationalDashboardSnapshot` from subsystem inputs.

    The builder is not thread-safe; build a fresh snapshot per evaluation.
    """

    def __init__(self, *, now: datetime | None = None) -> None:
        self._now = self._normalize(now)
        self._sources: list[SourceHealthInput] = []
        self._runs: list[IngestionRunInput] = []
        self._outbox_events: list[OutboxEventInput] = []
        self._notifications: list[NotificationInput] = []
        self._budgets: list[BudgetInput] = []
        self._search: SearchQualityInput = SearchQualityInput()
        self._series: list[MetricSeries] = []

    @staticmethod
    def _normalize(value: datetime | None) -> datetime:
        if value is None:
            return datetime.now(timezone.utc)
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value.astimezone(timezone.utc)

    # --- input population ---

    def add_source_health(self, *inputs: SourceHealthInput) -> None:
        self._sources.extend(inputs)

    def add_ingestion_runs(self, *inputs: IngestionRunInput) -> None:
        self._runs.extend(inputs)

    def add_outbox_events(self, *inputs: OutboxEventInput) -> None:
        self._outbox_events.extend(inputs)

    def add_notifications(self, *inputs: NotificationInput) -> None:
        self._notifications.extend(inputs)

    def add_budgets(self, *inputs: BudgetInput) -> None:
        self._budgets.extend(inputs)

    def add_search_quality(self, input: SearchQualityInput) -> None:
        self._search = input

    def add_metric_series(self, *series: MetricSeries) -> None:
        self._series.extend(series)

    # --- aggregation ---

    def build(self) -> OperationalDashboardSnapshot:
        source_agg = self._aggregate_sources()
        ing_agg = self._aggregate_ingestion()
        outbox_agg = self._aggregate_outbox()
        notif_agg = self._aggregate_notifications()
        budget_agg = self._aggregate_budgets()
        search_agg = self._aggregate_search()

        indicators: dict[str, HealthIndicator] = {}
        failure_count = 0

        src_indicator = self._source_health_indicator(source_agg)
        indicators["source_health"] = src_indicator
        failure_count += self._source_failures(src_indicator)

        ing_indicator = self._ingestion_indicator(ing_agg)
        indicators["ingestion"] = ing_indicator
        failure_count += self._ingestion_failures(ing_indicator)

        outbox_indicator = self._outbox_indicator(outbox_agg)
        indicators["outbox"] = outbox_indicator
        failure_count += self._outbox_failures(outbox_indicator)

        notif_indicator = self._notification_indicator(notif_agg)
        indicators["notifications"] = notif_indicator
        failure_count += self._notification_failures(notif_indicator)

        budget_indicator = self._budget_indicator(budget_agg)
        indicators["budgets"] = budget_indicator
        failure_count += self._budget_failures(budget_indicator)

        search_indicator = self._search_indicator(search_agg)
        indicators["search_quality"] = search_indicator
        failure_count += self._search_failures(search_indicator)

        overall_color, overall_severity = self._overall(
            list(indicators.values())
        )

        return OperationalDashboardSnapshot(
            timestamp=self._now,
            source_health=source_agg,
            ingestion=ing_agg,
            outbox=outbox_agg,
            notifications=notif_agg,
            budgets=budget_agg,
            search_quality=search_agg,
            indicators=indicators,
            overall_color=overall_color,
            overall_severity=overall_severity,
            failure_count=failure_count,
            metric_series=tuple(self._series),
        )

    # --- private aggregation helpers ---

    def _aggregate_sources(self) -> SourceHealthAggregate | None:
        if not self._sources:
            return None
        healthy = sum(
            1 for s in self._sources if s.status == "HEALTHY"
        )
        degraded = sum(
            1 for s in self._sources if s.status == "DEGRADED"
        )
        unavailable = sum(
            1 for s in self._sources if s.status == "UNAVAILABLE"
        )
        unavail_sources = tuple(
            s.source_code for s in self._sources if s.status == "UNAVAILABLE"
        )
        degr_sources = tuple(
            s.source_code for s in self._sources if s.status == "DEGRADED"
        )
        last_successes = [
            s.last_success_at for s in self._sources if s.last_success_at
        ]
        last_success_age = None
        if last_successes:
            most_recent = max(last_successes)
            last_success_age = (self._now - most_recent).total_seconds() / 60.0

        return SourceHealthAggregate(
            total=len(self._sources),
            healthy=healthy,
            degraded=degraded,
            unavailable=unavailable,
            last_success_age_minutes=last_success_age,
            unavailable_sources=unavail_sources,
            degraded_sources=degr_sources,
        )

    def _aggregate_ingestion(self) -> IngestionAggregate | None:
        if not self._runs:
            return None
        completed = sum(1 for r in self._runs if r.status == "COMPLETED")
        failed = sum(1 for r in self._runs if r.status == "FAILED")
        partial = sum(
            1 for r in self._runs if r.status == "PARTIAL_FAILED"
        )
        unavailable = sum(
            1 for r in self._runs if r.status == "SOURCE_UNAVAILABLE"
        )
        locked = sum(1 for r in self._runs if r.status == "LOCKED")
        total_processed = sum(r.processed for r in self._runs)
        total_failed = sum(r.failed for r in self._runs)
        total = len(self._runs)
        success_rate = (
            completed / total if total > 0 else 0.0
        )

        return IngestionAggregate(
            total_runs=total,
            completed=completed,
            failed=failed,
            partial_failed=partial,
            unavailable=unavailable,
            locked=locked,
            total_processed=total_processed,
            total_failed=total_failed,
            success_rate=success_rate,
        )

    def _aggregate_outbox(self) -> OutboxAggregate | None:
        if not self._outbox_events:
            return None
        pending = sum(
            1 for e in self._outbox_events if e.status == "PENDING"
        )
        processing = sum(
            1 for e in self._outbox_events if e.status == "PROCESSING"
        )
        delivered = sum(
            1 for e in self._outbox_events if e.status == "DELIVERED"
        )
        failed = sum(
            1 for e in self._outbox_events if e.status == "FAILED"
        )
        dead_lettered = sum(
            1 for e in self._outbox_events if e.dead_lettered
        )
        total = len(self._outbox_events)

        return OutboxAggregate(
            pending=pending,
            processing=processing,
            delivered=delivered,
            failed=failed,
            dead_lettered=dead_lettered,
            total=total,
        )

    def _aggregate_notifications(self) -> NotificationAggregate | None:
        if not self._notifications:
            return None
        sent = sum(1 for n in self._notifications if n.status == "SENT")
        failed = sum(1 for n in self._notifications if n.status == "FAILED")
        pending = sum(1 for n in self._notifications if n.status == "PENDING")
        total = len(self._notifications)
        delivery_rate = sent / total if total > 0 else 0.0
        failure_rate = failed / total if total > 0 else 0.0

        return NotificationAggregate(
            total=total,
            sent=sent,
            failed=failed,
            pending=pending,
            delivery_rate=delivery_rate,
            failure_rate=failure_rate,
        )

    def _aggregate_budgets(self) -> BudgetAggregate | None:
        if not self._budgets:
            return None
        critical = sum(1 for b in self._budgets if b.state == "CRITICAL")
        exhausted = sum(1 for b in self._budgets if b.state == "EXHAUSTED")
        warning = sum(1 for b in self._budgets if b.state == "WARNING")
        max_util = max(
            (b.utilization for b in self._budgets),
            default=0.0,
        )
        ex_metrics = tuple(
            b.metric for b in self._budgets if b.state == "EXHAUSTED"
        )

        return BudgetAggregate(
            total_metrics=len(self._budgets),
            critical=critical,
            exhausted=exhausted,
            warning=warning,
            max_utilization=max_util,
            exhausted_metrics=ex_metrics,
        )

    def _aggregate_search(self) -> SearchQualityAggregate | None:
        search = self._search
        if search.total_queries == 0:
            return None
        success_rate = (
            search.success_queries / search.total_queries
        )
        no_result_rate = (
            search.no_result_queries / search.total_queries
        )
        avg_latency = (
            search.latency_ms_total / search.latency_sample_count
            if search.latency_sample_count > 0
            else 0.0
        )

        return SearchQualityAggregate(
            total_queries=search.total_queries,
            success_rate=success_rate,
            no_result_rate=no_result_rate,
            avg_latency_ms=avg_latency,
        )

    # --- indicator builders ---

    @staticmethod
    def _source_health_indicator(
        agg: SourceHealthAggregate | None,
    ) -> HealthIndicator:
        if agg is None:
            return HealthIndicator(
                subsystem="source_health",
                color=HealthColor.YELLOW,
                severity=Severity.NOTICE,
                value=0.0,
                detail="no source health data",
            )
        if agg.unavailable > 0:
            color = HealthColor.RED
            severity = Severity.CRITICAL
        elif agg.degraded > 0:
            color = HealthColor.YELLOW
            severity = Severity.WARNING
        else:
            color = HealthColor.GREEN
            severity = Severity.OK
        healthy_ratio = (
            agg.healthy / agg.total if agg.total > 0 else 0.0
        )
        return HealthIndicator(
            subsystem="source_health",
            color=color,
            severity=severity,
            value=healthy_ratio,
            detail=(
                f"{agg.total} sources: {agg.healthy} healthy, "
                f"{agg.degraded} degraded, {agg.unavailable} unavailable"
            ),
            metric_count=agg.total,
        )

    @staticmethod
    def _ingestion_indicator(
        agg: IngestionAggregate | None,
    ) -> HealthIndicator:
        if agg is None:
            return HealthIndicator(
                subsystem="ingestion",
                color=HealthColor.YELLOW,
                severity=Severity.NOTICE,
                value=0.0,
                detail="no ingestion data",
            )
        if agg.failed > 0 and agg.completed == 0:
            color = HealthColor.RED
            severity = Severity.CRITICAL
        elif agg.failed > 0 or agg.partial_failed > 0:
            color = HealthColor.YELLOW
            severity = Severity.WARNING
        else:
            color = HealthColor.GREEN
            severity = Severity.OK
        return HealthIndicator(
            subsystem="ingestion",
            color=color,
            severity=severity,
            value=agg.success_rate,
            detail=(
                f"{agg.total_runs} runs: {agg.completed} completed, "
                f"{agg.failed} failed, {agg.partial_failed} partial"
            ),
            metric_count=agg.total_runs,
        )

    @staticmethod
    def _outbox_indicator(agg: OutboxAggregate | None) -> HealthIndicator:
        if agg is None:
            return HealthIndicator(
                subsystem="outbox",
                color=HealthColor.YELLOW,
                severity=Severity.NOTICE,
                value=0.0,
                detail="no outbox data",
            )
        if agg.dead_lettered > 0:
            color = HealthColor.RED
            severity = Severity.CRITICAL
        elif agg.failed > 0 or agg.pending > 100:
            color = HealthColor.YELLOW
            severity = Severity.WARNING
        else:
            color = HealthColor.GREEN
            severity = Severity.OK
        backlog_ratio = (
            (agg.pending + agg.processing) / agg.total
            if agg.total > 0
            else 0.0
        )
        return HealthIndicator(
            subsystem="outbox",
            color=color,
            severity=severity,
            value=backlog_ratio,
            detail=(
                f"{agg.pending} pending, {agg.processing} processing, "
                f"{agg.failed} failed, {agg.dead_lettered} dead-lettered"
            ),
            metric_count=agg.total,
        )

    @staticmethod
    def _notification_indicator(
        agg: NotificationAggregate | None,
    ) -> HealthIndicator:
        if agg is None:
            return HealthIndicator(
                subsystem="notifications",
                color=HealthColor.YELLOW,
                severity=Severity.NOTICE,
                value=0.0,
                detail="no notification data",
            )
        if agg.failure_rate > 0.5:
            color = HealthColor.RED
            severity = Severity.CRITICAL
        elif agg.failure_rate > 0.1:
            color = HealthColor.YELLOW
            severity = Severity.WARNING
        else:
            color = HealthColor.GREEN
            severity = Severity.OK
        return HealthIndicator(
            subsystem="notifications",
            color=color,
            severity=severity,
            value=1.0 - agg.failure_rate,
            detail=(
                f"{agg.total} notifications: {agg.sent} sent, "
                f"{agg.failed} failed, delivery rate {agg.delivery_rate:.1%}"
            ),
            metric_count=agg.total,
        )

    @staticmethod
    def _budget_indicator(agg: BudgetAggregate | None) -> HealthIndicator:
        if agg is None:
            return HealthIndicator(
                subsystem="budgets",
                color=HealthColor.YELLOW,
                severity=Severity.NOTICE,
                value=0.0,
                detail="no budget data",
            )
        if agg.exhausted > 0:
            color = HealthColor.RED
            severity = Severity.CRITICAL
        elif agg.critical > 0 or agg.warning > 0:
            color = HealthColor.YELLOW
            severity = Severity.WARNING
        else:
            color = HealthColor.GREEN
            severity = Severity.OK
        return HealthIndicator(
            subsystem="budgets",
            color=color,
            severity=severity,
            value=agg.max_utilization,
            detail=(
                f"{agg.total_metrics} metrics tracked, "
                f"max utilization {agg.max_utilization:.1%}, "
                f"{agg.exhausted} exhausted"
            ),
            metric_count=agg.total_metrics,
        )

    @staticmethod
    def _search_indicator(
        agg: SearchQualityAggregate | None,
    ) -> HealthIndicator:
        if agg is None:
            return HealthIndicator(
                subsystem="search_quality",
                color=HealthColor.YELLOW,
                severity=Severity.NOTICE,
                value=0.0,
                detail="no search data",
            )
        if agg.no_result_rate > 0.5:
            color = HealthColor.RED
            severity = Severity.CRITICAL
        elif agg.no_result_rate > 0.2:
            color = HealthColor.YELLOW
            severity = Severity.WARNING
        else:
            color = HealthColor.GREEN
            severity = Severity.OK
        return HealthIndicator(
            subsystem="search_quality",
            color=color,
            severity=severity,
            value=agg.success_rate,
            detail=(
                f"{agg.total_queries} queries, "
                f"success rate {agg.success_rate:.1%}, "
                f"no-result rate {agg.no_result_rate:.1%}, "
                f"avg latency {agg.avg_latency_ms:.0f}ms"
            ),
            metric_count=agg.total_queries,
        )

    # --- failure counting ---

    @staticmethod
    def _source_failures(indicator: HealthIndicator) -> int:
        if indicator.color is HealthColor.RED:
            return 1
        return 0

    @staticmethod
    def _ingestion_failures(indicator: HealthIndicator) -> int:
        if indicator.color is HealthColor.RED:
            return 1
        return 0

    @staticmethod
    def _outbox_failures(indicator: HealthIndicator) -> int:
        return 1 if indicator.color is HealthColor.RED else 0

    @staticmethod
    def _notification_failures(indicator: HealthIndicator) -> int:
        return 1 if indicator.color is HealthColor.RED else 0

    @staticmethod
    def _budget_failures(indicator: HealthIndicator) -> int:
        return 1 if indicator.color is HealthColor.RED else 0

    @staticmethod
    def _search_failures(indicator: HealthIndicator) -> int:
        return 1 if indicator.color is HealthColor.RED else 0

    # --- overall ---

    @staticmethod
    def _overall(
        indicators: Sequence[HealthIndicator],
    ) -> tuple[HealthColor, Severity]:
        if not indicators:
            return HealthColor.GREEN, Severity.OK
        if any(i.color is HealthColor.RED for i in indicators):
            return HealthColor.RED, Severity.CRITICAL
        if any(i.color is HealthColor.YELLOW for i in indicators):
            return HealthColor.YELLOW, Severity.WARNING
        return HealthColor.GREEN, Severity.OK
