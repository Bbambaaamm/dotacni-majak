"""Canonical status reconciliation policy.

This module implements the M10 policy for determining a grant call's
canonical ``current_status`` from one or more authoritative source signals.

Design principles
-----------------
* **Deterministic & idempotent** — identical inputs always produce identical
  outputs.  No hidden state, no randomness, no wall-clock time dependency.
* **Fail-closed on ambiguity** — conflicting or unverifiable signals never
  produce a destructive transition (e.g. OPEN→CLOSED).  When the policy
  cannot safely decide, it returns ``UNKNOWN`` and the caller must preserve
  the last known good status.
* **UNKNOWN != FAIL** — an unknown/unmapped native status is reported as
  ``UNKNOWN`` with ``LOW`` confidence, not silently defaulted to ``DRAFT``.
* **Terminal authority** — only ``OFFICIAL`` or ``OFFICIAL_OPEN_DATA``
  sources may assert terminal end-of-life statuses (CLOSED/CANCELLED/
  ARCHIVED).  A ``SECONDARY`` source claiming a terminal status is treated
  as degraded and never produces a destructive transition.

The module is deliberately stdlib-only (``enum`` / ``dataclasses`` /
``datetime``) so it can be imported and unit-tested without the full
source-sdk dependency tree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class AuthorityLevel(str, Enum):
    """Source authority level (mirrors source_sdk.models.AuthorityLevel)."""

    OFFICIAL = "OFFICIAL"
    OFFICIAL_OPEN_DATA = "OFFICIAL_OPEN_DATA"
    SECONDARY = "SECONDARY"


# Authority precedence: higher value = higher authority in conflict resolution.
_AUTHORITY_PRECEDENCE: dict[AuthorityLevel, int] = {
    AuthorityLevel.OFFICIAL: 3,
    AuthorityLevel.OFFICIAL_OPEN_DATA: 2,
    AuthorityLevel.SECONDARY: 1,
}

# Terminal statuses that represent definitive end-of-life states.
# Only OFFICIAL or OFFICIAL_OPEN_DATA sources may assert them.
_TERMINAL_STATUSES: frozenset[str] = frozenset({"CLOSED", "CANCELLED", "ARCHIVED"})

# Active (non-terminal) lifecycle statuses.
_ACTIVE_STATUSES: frozenset[str] = frozenset(
    {"DRAFT", "ANNOUNCED", "PLANNED", "OPEN", "PAUSED"}
)

# All valid canonical status values.
_CANONICAL_VALUES: frozenset[str] = _TERMINAL_STATUSES | _ACTIVE_STATUSES

# Special sentinel returned by :func:`reconcile_status` when the policy
# cannot safely determine a canonical status.  The caller must preserve the
# last known good status — never emit UNKNOWN to canonical storage.
UNKNOWN_STATUS = "UNKNOWN"


class StatusConfidence(str, Enum):
    """Confidence level in the reconciled canonical status."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class StatusFallbackPolicy(str, Enum):
    """What to do when a native status does not appear in the source map."""

    UNKNOWN = "unknown"
    """Return UNKNOWN (fail-closed). Preserves last-known-good."""

    PASSTHROUGH = "passthrough"
    """If the native value is already a canonical status, use it; otherwise UNKNOWN."""

    DRAFT = "draft"
    """Back-compat fallback: unmapped native status becomes DRAFT."""


@dataclass(frozen=True, slots=True)
class SourceStatusMap:
    """Per-source native-to-canonical status mapping.

    ``mapping`` translates native status strings (upper-cased, stripped) to
    canonical status values.  ``fallback`` controls what happens when a native
    status is not found in ``mapping`` and is not already canonical.
    """

    source_code: str
    mapping: dict[str, str] = field(default_factory=dict)
    fallback: StatusFallbackPolicy = StatusFallbackPolicy.UNKNOWN

    def map_native(self, native_status: str | None) -> str:
        """Return the canonical status for *native_status*.

        Returns ``UNKNOWN_STATUS`` when the status cannot be mapped and the
        fallback policy does not resolve it.
        """
        if native_status is None:
            return UNKNOWN_STATUS
        cleaned = native_status.strip().upper()
        if not cleaned:
            return UNKNOWN_STATUS
        # Explicit mapping takes precedence.
        if cleaned in self.mapping:
            mapped = self.mapping[cleaned]
            if mapped in _CANONICAL_VALUES:
                return mapped
            return UNKNOWN_STATUS
        # No explicit mapping: apply fallback policy.
        if self.fallback is StatusFallbackPolicy.PASSTHROUGH:
            if cleaned in _CANONICAL_VALUES:
                return cleaned
            return UNKNOWN_STATUS
        if self.fallback is StatusFallbackPolicy.DRAFT:
            if cleaned in _CANONICAL_VALUES:
                return cleaned
            return "DRAFT"
        # StatusFallbackPolicy.UNKNOWN (default)
        if cleaned in _CANONICAL_VALUES:
            return cleaned
        return UNKNOWN_STATUS


@dataclass(frozen=True, slots=True)
class StatusSignal:
    """A single status claim from a source for a canonical grant call.

    Attributes
    ----------
    source_code:
        Source adapter code (e.g. ``"OPTAK"``, ``"EU_FT"``).
    authority:
        Authority level of the source that produced this signal.
    native_status:
        The raw status string from the source, before canonical mapping.
    canonical_status:
        Pre-resolved canonical status if the connector already mapped it
        (e.g. the connector's own ``_status()`` function).  When set, this
        takes precedence over the source status map.
    captured_at:
        When the signal was observed.  Used as a secondary tiebreaker in
        conflict resolution.
    version_id:
        Optional content version hash that produced this signal, for
        idempotency and traceability.
    """

    source_code: str
    authority: AuthorityLevel
    native_status: str | None
    captured_at: datetime
    canonical_status: str | None = None
    version_id: str | None = None
    source_run_id: str | None = None


@dataclass(frozen=True, slots=True)
class StatusReconciliationResult:
    """Output of :func:`reconcile_status`.

    ``canonical_status`` is a valid canonical status value **or**
    ``UNKNOWN_STATUS``.  When ``UNKNOWN_STATUS``, the caller must preserve
    the last known good status — never emit UNKNOWN to canonical storage.
    """

    canonical_status: str
    confidence: StatusConfidence
    provenance_source: str | None
    conflict: bool
    warnings: tuple[str, ...]
    signal_count: int
    evaluated_at: datetime
    raw_canonical_signals: tuple[str, ...]


# ---------------------------------------------------------------------------
# Built-in source status maps
# ---------------------------------------------------------------------------

# EU Funding & Tenders uses numeric status codes in its API.
SOURCE_STATUS_MAPS: dict[str, SourceStatusMap] = {
    "EU_FT": SourceStatusMap(
        source_code="EU_FT",
        mapping={
            "31094501": "PLANNED",
            "31094502": "OPEN",
            "31094503": "CLOSED",
        },
        fallback=StatusFallbackPolicy.PASSTHROUGH,
    ),
    # IROP matches Czech text patterns to canonical statuses.
    "IROP": SourceStatusMap(
        source_code="IROP",
        mapping={
            "ZRUŠENA": "CANCELLED",
            "ZRUŠENÝ": "CANCELLED",
            "ZRUŠENÁ": "CANCELLED",
            "ZRUŠENO": "CANCELLED",
            "POZASTAVENA": "PAUSED",
            "POZASTAVENÝ": "PAUSED",
            "OTEVŘENÁ": "OPEN",
            "OTEVŘENÝ": "OPEN",
            "PLÁNOVANÁ": "PLANNED",
            "PLÁNOVANÝ": "PLANNED",
            "UZAVŘENÁ": "CLOSED",
            "UZAVŘENÝ": "CLOSED",
            "UKONČENÁ": "CLOSED",
            "UKONČENÝ": "CLOSED",
            "ARCHIVOVÁNA": "ARCHIVED",
        },
        fallback=StatusFallbackPolicy.PASSTHROUGH,
    ),
    # Modernization Fund uses Czech body-text detection plus canonical passthrough.
    "MODERNIZATION_FUND": SourceStatusMap(
        source_code="MODERNIZATION_FUND",
        mapping={
            "VÝZVA BYLA ZRUŠENA": "CANCELLED",
            "VÝZVA JE ZRUŠENA": "CANCELLED",
            "PŘÍJEM ŽÁDOSTI BYL POZASTAVEN": "PAUSED",
            "OPEN": "OPEN",
            "CLOSED": "CLOSED",
            "PLANNED": "PLANNED",
            "CANCELLED": "CANCELLED",
            "PAUSED": "PAUSED",
            "ANNOUNCED": "ANNOUNCED",
            "ARCHIVED": "ARCHIVED",
        },
        fallback=StatusFallbackPolicy.PASSTHROUGH,
    ),
    # DotaceEU sources produce Czech status text.
    "DOTACEEU": SourceStatusMap(
        source_code="DOTACEEU",
        mapping={
            "OTEVŘENÁ": "OPEN",
            "OTEVŘENÝ": "OPEN",
            "UZAVŘENÁ": "CLOSED",
            "UZAVŘENÝ": "CLOSED",
            "UKONČENÁ": "CLOSED",
            "UKONČENÝ": "CLOSED",
            "PLÁNOVANÁ": "PLANNED",
            "PLÁNOVANÝ": "PLANNED",
            "ZRUŠENÁ": "CANCELLED",
            "ZRUŠENÝ": "CANCELLED",
            "ARCHIVOVÁNA": "ARCHIVED",
            "ANONCOVANÁ": "ANNOUNCED",
            "ANONCOVANÝ": "ANNOUNCED",
        },
        fallback=StatusFallbackPolicy.PASSTHROUGH,
    ),
}

# Sources whose connectors produce canonical status names directly or
# "UNKNOWN" — they use the passthrough fallback by default.
_PASSTHROUGH_SOURCES: frozenset[str] = frozenset({
    "OPTAK",           # produces OPEN/CLOSED/PLANNED/CANCELLED/UNKNOWN
    "NSA",             # produces canonical statuses
    "MK",              # produces OPEN/CLOSED/UNKNOWN
    "LIBERECKY",       # produces ANNOUNCED/PLANNED/OPEN/CLOSED
    "JIHOCESKY",       # produces OPEN/CLOSED/etc.
    "USTECKY",         # produces OPEN/CLOSED/etc.
    "MMR",             # produces ANNOUNCED/PLANNED/OPEN/CLOSED
    "TACR",            # produces OPEN
    "PRAHA",           # produces OPEN/CLOSED/etc.
    "ZLÍNSKÝ",         # produces OPEN/CLOSED/etc.
    "KARLOVARSKÝ",     # produces OPEN/CLOSED/UNKNOWN
    "STREDCESKÝ",      # produces ANNOUNCED/PLANNED/OPEN/CLOSED
    "MORAVSKOSLEZSKÝ", # produces OPEN/CLOSED/etc.
    "OLOMOUC",         # produces OPEN/CLOSED/etc.
    "PARDUBICE",       # produces OPEN/CLOSED/etc.
    "PLEŠEN",          # produces OPEN/CLOSED/etc.
    "VÝSOČINA",        # produces ANNOUNCEMENT/OPEN/CLOSED
    "MSMT",            # produces canonical statuses
    "MPSV",            # produces canonical statuses
    "JDP",             # produces canonical statuses
})

for _code in _PASSTHROUGH_SOURCES:
    if _code not in SOURCE_STATUS_MAPS:
        SOURCE_STATUS_MAPS[_code] = SourceStatusMap(
            source_code=_code,
            mapping={},
            fallback=StatusFallbackPolicy.PASSTHROUGH,
        )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _utc(value: datetime | None = None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("datetime must be timezone-aware")
    return current.astimezone(timezone.utc)


def _to_authority(value: str | AuthorityLevel) -> AuthorityLevel:
    if isinstance(value, AuthorityLevel):
        return value
    return AuthorityLevel(str(value).upper())


def _get_status_map(source_code: str) -> SourceStatusMap:
    """Return the status map for *source_code*, defaulting to passthrough."""
    return SOURCE_STATUS_MAPS.get(
        source_code,
        SourceStatusMap(
            source_code=source_code,
            mapping={},
            fallback=StatusFallbackPolicy.PASSTHROUGH,
        ),
    )


def _signal_sort_key(signal: StatusSignal) -> tuple[int, float, str]:
    """Deterministic sort key: authority DESC, captured_at DESC, source_code ASC.

    Smaller key = higher priority.  Use ``min()`` or ``sorted()[0]`` to pick
    the highest-priority signal.
    """
    auth = _AUTHORITY_PRECEDENCE[_to_authority(signal.authority)]
    captured = signal.captured_at
    if captured.tzinfo is None:
        captured = captured.replace(tzinfo=timezone.utc)
    return (-auth, -captured.timestamp(), signal.source_code)


def _resolve_canonical(signal: StatusSignal) -> tuple[str, bool]:
    """Map a single signal to canonical status.

    Returns ``(canonical_status, was_unmapped)`` where ``was_unmapped`` is
    True when the native status could not be determined.
    """
    if signal.canonical_status is not None:
        if signal.canonical_status in _CANONICAL_VALUES:
            return signal.canonical_status, False
        return UNKNOWN_STATUS, True
    status_map = _get_status_map(signal.source_code)
    result = status_map.map_native(signal.native_status)
    return result, result == UNKNOWN_STATUS


def _confidence_for(authority: AuthorityLevel) -> StatusConfidence:
    if authority in (AuthorityLevel.OFFICIAL, AuthorityLevel.OFFICIAL_OPEN_DATA):
        return StatusConfidence.HIGH
    return StatusConfidence.LOW


def _highest_priority(
    pairs: list[tuple[StatusSignal, str]],
) -> StatusSignal:
    """Return the highest-priority signal from *pairs*."""
    return min(pairs, key=lambda pair: _signal_sort_key(pair[0]))[0]


# ---------------------------------------------------------------------------
# Core reconciliation
# ---------------------------------------------------------------------------

def reconcile_status(
    signals: list[StatusSignal],
    *,
    now: datetime | None = None,
) -> StatusReconciliationResult:
    """Reconcile one or more status signals into a single canonical status.

    Policy
    ~~~~~~
    1. **Map** each signal's native status to canonical via the source's
       :class:`SourceStatusMap`.  Unmapped signals are dropped with a warning.
    2. **Strip unauthorized terminals** — a ``SECONDARY`` source claiming a
       terminal status (CLOSED/CANCELLED/ARCHIVED) is blocked (fail-closed).
    3. **Agree** — if all remaining mapped signals agree → that status wins.
       Confidence is ``HIGH`` for OFFICIAL/OFFICIAL_OPEN_DATA, ``LOW`` for
       SECONDARY.
    4. **Conflict** — when multiple distinct canonical statuses remain:

       * Sort by authority DESC, captured_at DESC, source_code ASC.
       * The **highest-authority tier** determines the winner.
       * If the top tier has a single distinct status → that status wins
         (lower-authority conflicts are overridden).  Confidence from the
         winning signal's authority.
       * If the top tier has **multiple distinct statuses** → ``UNKNOWN``
         (fail-closed: same-authority disagreement is unresolvable).

    5. The result never mutates storage.  ``UNKNOWN`` means the caller must
       preserve the last known good status.

    Parameters
    ----------
    signals:
        All status signals observed for a single canonical grant call.
    now:
        Evaluation timestamp for observability (does not affect the result).

    Returns
    -------
    StatusReconciliationResult
        Contains the canonical status (or ``UNKNOWN_STATUS``), confidence
        level, winning source provenance, conflict flag, warnings, and
        raw signal snapshot for observability.
    """
    evaluated_at = _utc(now)
    warnings: list[str] = []

    if not signals:
        return StatusReconciliationResult(
            canonical_status=UNKNOWN_STATUS,
            confidence=StatusConfidence.LOW,
            provenance_source=None,
            conflict=False,
            warnings=("no status signals provided",),
            signal_count=0,
            evaluated_at=evaluated_at,
            raw_canonical_signals=(),
        )

    # Step 1: map each signal to canonical.
    mapped: list[tuple[StatusSignal, str]] = []
    for signal in signals:
        canonical, was_unmapped = _resolve_canonical(signal)
        if was_unmapped:
            warnings.append(
                f"source {signal.source_code}: native status "
                f"{signal.native_status!r} could not be mapped to canonical"
            )
        else:
            mapped.append((signal, canonical))

    raw_canonical_signals = tuple(
        s.canonical_status or s.native_status or "UNKNOWN"
        for s in signals
    )

    # Step 2: all unmapped → UNKNOWN.
    if not mapped:
        return StatusReconciliationResult(
            canonical_status=UNKNOWN_STATUS,
            confidence=StatusConfidence.LOW,
            provenance_source=None,
            conflict=len(signals) > 0,
            warnings=tuple(warnings),
            signal_count=len(signals),
            evaluated_at=evaluated_at,
            raw_canonical_signals=raw_canonical_signals,
        )

    # Step 3: strip unauthorized terminal claims from SECONDARY sources.
    filtered = _strip_unauthorized_terminals(mapped, warnings)

    if not filtered:
        return StatusReconciliationResult(
            canonical_status=UNKNOWN_STATUS,
            confidence=StatusConfidence.LOW,
            provenance_source=None,
            conflict=True,
            warnings=tuple(warnings),
            signal_count=len(signals),
            evaluated_at=evaluated_at,
            raw_canonical_signals=raw_canonical_signals,
        )

    # Step 4: check for agreement.
    distinct = {status for _, status in filtered}
    if len(distinct) == 1:
        agreed = distinct.pop()
        best = _highest_priority(filtered)
        return StatusReconciliationResult(
            canonical_status=agreed,
            confidence=_confidence_for(_to_authority(best.authority)),
            provenance_source=best.source_code,
            conflict=False,
            warnings=tuple(warnings),
            signal_count=len(signals),
            evaluated_at=evaluated_at,
            raw_canonical_signals=raw_canonical_signals,
        )

    # Step 5: conflict resolution.
    return _resolve_conflict(filtered, warnings, signals, evaluated_at,
                             raw_canonical_signals)


def _strip_unauthorized_terminals(
    mapped: list[tuple[StatusSignal, str]],
    warnings: list[str],
) -> list[tuple[StatusSignal, str]]:
    """Remove terminal-status claims from SECONDARY sources (fail-closed)."""
    result: list[tuple[StatusSignal, str]] = []
    for signal, canonical in mapped:
        if (
            canonical in _TERMINAL_STATUSES
            and _to_authority(signal.authority) == AuthorityLevel.SECONDARY
        ):
            warnings.append(
                f"terminal status {canonical} from SECONDARY source "
                f"{signal.source_code} is not authoritative; "
                f"claim dropped"
            )
        else:
            result.append((signal, canonical))
    return result


def _resolve_conflict(
    filtered: list[tuple[StatusSignal, str]],
    warnings: list[str],
    original_signals: list[StatusSignal],
    evaluated_at: datetime,
    raw_canonical_signals: tuple[str, ...],
) -> StatusReconciliationResult:
    """Resolve a conflict among mapped signals with distinct statuses.

    Conflict resolution is simple and consistent:
    * Sort by authority DESC, captured_at DESC, source_code ASC.
    * The highest-authority tier wins if it has a single distinct status.
    * If the highest-authority tier has multiple distinct statuses
      (same-authority disagreement) → UNKNOWN (fail-closed).
    """
    sorted_mapped = sorted(filtered, key=lambda pair: _signal_sort_key(pair[0]))
    top_auth = _to_authority(sorted_mapped[0][0].authority)
    top_tier = [
        pair for pair in sorted_mapped
        if _to_authority(pair[0].authority) == top_auth
    ]
    top_statuses = {status for _, status in top_tier}

    if len(top_statuses) == 1:
        # Highest-authority tier is unified; it wins over lower-tier conflicts.
        winning_status = top_statuses.pop()
        winning_signal = sorted_mapped[0][0]
        warnings.append(
            f"authority {top_auth.value} wins conflict: "
            f"status {winning_status}; lower-authority signals disagree"
        )
        return StatusReconciliationResult(
            canonical_status=winning_status,
            confidence=_confidence_for(top_auth),
            provenance_source=winning_signal.source_code,
            conflict=True,
            warnings=tuple(warnings),
            signal_count=len(original_signals),
            evaluated_at=evaluated_at,
            raw_canonical_signals=raw_canonical_signals,
        )

    # Same-authority disagreement in the top tier → fail-closed UNKNOWN.
    if len(top_statuses & _TERMINAL_STATUSES) > 1:
        warnings.append(
            f"conflicting terminal statuses {sorted(top_statuses)} from "
            f"authority tier {top_auth.value}; result is UNKNOWN"
        )
    else:
        warnings.append(
            f"conflicting statuses {sorted(top_statuses)} from "
            f"authority tier {top_auth.value}; result is UNKNOWN"
        )
    return StatusReconciliationResult(
        canonical_status=UNKNOWN_STATUS,
        confidence=StatusConfidence.LOW,
        provenance_source=None,
        conflict=True,
        warnings=tuple(warnings),
        signal_count=len(original_signals),
        evaluated_at=evaluated_at,
        raw_canonical_signals=raw_canonical_signals,
    )


# ---------------------------------------------------------------------------
# Backwards-compatible single-signal helper
# ---------------------------------------------------------------------------

def canonical_status(value: str | None, *, mapping: dict[str, str] | None = None) -> str:
    """Map a single native status to canonical (backwards-compatible).

    Uses :class:`SourceStatusMap` internally.  Unlike the legacy
    ``canonical_status`` that defaulted to ``"DRAFT"`` for unmapped values,
    this returns ``UNKNOWN_STATUS`` when no mapping applies and the value
    is not already a canonical status.

    For explicit per-source maps use :func:`reconcile_status` with
    :class:`StatusSignal`.
    """
    if mapping is not None:
        status_map = SourceStatusMap(
            source_code="inline",
            mapping=mapping,
            fallback=StatusFallbackPolicy.PASSTHROUGH,
        )
    else:
        status_map = _get_status_map("DEFAULT")
    return status_map.map_native(value)
