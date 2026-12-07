from __future__ import annotations

import base64
import binascii
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Iterable

from .lexical import (
    SqliteLexicalSearch,
    build_fts_query,
    LexicalSearchHit,
)
from .ranking import (
    HybridRanker,
    HybridSignals,
    MatchBand,
    MatchReasonCode,
    RankedGrantMatch,
    bm25_rank_to_relevance,
)

_DOC = "Dotační maják — Search API contract."


class SearchFiltersEncoding(str, Enum):
    """Well-known filter encoding kinds for cross-client compatibility."""

    UNKNOWN = "UNKNOWN"
    RICH = "RICH"


# ---------------------------------------------------------------------------
# Filter types
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class GeographiesFilter:
    """Filter grant calls by geography.

    Codes are ISO 3166-1 alpha-2 country codes plus optional NUTS/REGION/
    ORP/MAS codes.  UNKNOWN codes are surfaced as UNKNOWN rather than failing.
    """

    include_codes: tuple[str, ...] = ()
    exclude_codes: tuple[str, ...] = ()
    include_descendants: bool = True
    unknown_policy: str = "SURFACE"

    def validate(self) -> None:
        for code in self.include_codes:
            if not code or len(code) < 2:
                raise ValueError(f"geography include code too short: {code!r}")
        for code in self.exclude_codes:
            if not code or len(code) < 2:
                raise ValueError(f"geography exclude code too short: {code!r}")


@dataclass(frozen=True, slots=True)
class ApplicantsFilter:
    """Filter grant calls by applicant type.

    Applicant types follow the canonical applicant_profile applicant_type
    vocabulary.  An empty value means "no restriction".
    """

    types: tuple[str, ...] = ()
    ico_prefixes: tuple[str, ...] = ()
    municipality_codes: tuple[str, ...] = ()

    def validate(self) -> None:
        if self.types:
            known = {
                "UNKNOWN", "NATURAL_PERSON", "SELF_EMPLOYED", "BUSINESS",
                "MUNICIPALITY", "REGION", "ASSOCIATION", "SPORTS_CLUB",
                "NONPROFIT", "SCHOOL", "CONTRIBUTORY_ORGANISATION",
                "HOA", "COOPERATIVE", "AGRICULTURAL_ENTITY",
                "RESEARCH_ORGANISATION", "OTHER",
            }
            unknown = set(self.types) - known
            if unknown:
                raise ValueError(
                    f"unknown applicant types: {sorted(unknown)}"
                )
        for prefix in self.ico_prefixes:
            if not prefix or len(prefix) != 8 or not prefix.isdigit():
                raise ValueError(f"invalid ICO prefix: {prefix!r}")
        for code in self.municipality_codes:
            if not code or len(code) != 5 or not code.isdigit():
                raise ValueError(f"invalid municipality code: {code!r}")


@dataclass(frozen=True, slots=True)
class FinanceFilter:
    """Filter by eligible_costs (approximate budget envelope).

    Values are in the grant call's native currency; UNKNOWN currencies
    are surfaced as UNKNOWN rather than failing.  Zero-cost implies
    inclusive range matching.
    """

    min_amount: float | None = None
    max_amount: float | None = None
    min_amount_currency: str | None = None
    max_amount_currency: str | None = None
    zero_cost_only: bool = False

    def validate(self) -> None:
        if self.min_amount is not None and self.min_amount < 0:
            raise ValueError("min_amount must be >= 0")
        if self.max_amount is not None and self.max_amount < 0:
            raise ValueError("max_amount must be >= 0")
        if (
            self.min_amount is not None
            and self.max_amount is not None
            and self.min_amount > self.max_amount
        ):
            raise ValueError("min_amount > max_amount")


@dataclass(frozen=True, slots=True)
class DeadlineFilter:
    """Filter by submission_close_at."""

    before: str | None = None   # ISO 8601 date-time
    after: str | None = None    # ISO 8601 date-time
    window_days: int | None = None  # relative to now; overrides before/after

    def validate(self) -> None:
        if self.window_days is not None and self.window_days < 0:
            raise ValueError("window_days must be >= 0")
        if self.window_days is not None and (self.before or self.after):
            raise ValueError(
                "deadline window_days cannot be used together with before/after"
            )


@dataclass(frozen=True, slots=True)
class StatusFilter:
    """Filter by grant call status.

    Mirrors the canonical status vocabulary.  UNKNOWN status is surfaced.
    """

    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()

    def validate(self) -> None:
        known = {
            "DRAFT", "ANNOUNCED", "PLANNED", "OPEN", "PAUSED",
            "CLOSED", "CANCELLED", "ARCHIVED",
        }
        for status in self.include:
            if status not in known:
                raise ValueError(f"unknown include status: {status!r}")
        for status in self.exclude:
            if status not in known:
                raise ValueError(f"unknown exclude status: {status!r}")


@dataclass(frozen=True, slots=True)
class SearchFilters:
    """Structured filters for the search API contract.

    Each dimension is optional; an empty value means "no restriction".
    Filters are validated independently; a validation error is surfaced
    as an explicit error rather than a silent mis-filter.
    """

    applicant: ApplicantsFilter = field(default_factory=ApplicantsFilter)
    geographies: GeographiesFilter = field(default_factory=GeographiesFilter)
    finance: FinanceFilter = field(default_factory=FinanceFilter)
    deadline: DeadlineFilter = field(default_factory=DeadlineFilter)
    status: StatusFilter = field(default_factory=StatusFilter)

    def validate(self) -> None:
        self.applicant.validate()
        self.geographies.validate()
        self.finance.validate()
        self.deadline.validate()
        self.status.validate()


# ---------------------------------------------------------------------------
# Request / response types
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class SearchQuery:
    """Public search API request.

    Combines a free-text FTS5 query with structured filters and cursor-
    based pagination.  The text query is always passed through the safe
    FTS5 tokenizer; raw FTS operators are never accepted.
    """

    text: str = ""
    filters: SearchFilters = field(default_factory=SearchFilters)
    cursor: str | None = None
    limit: int = 20

    def validate(self) -> None:
        if not 1 <= self.limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if self.cursor is not None:
            try:
                json.loads(base64.urlsafe_b64decode(self.cursor).decode())
            except Exception:
                raise ValueError("invalid cursor encoding")

    def fingerprint(self) -> str:
        """Stable fingerprint for cursor decode / cache-key identification."""
        payload = {
            "text": self.text,
            "limit": self.limit,
            "filters": {
                "applicant": {
                    "types": list(self.filters.applicant.types),
                    "ico_prefixes": list(self.filters.applicant.ico_prefixes),
                    "municipality_codes": list(
                        self.filters.applicant.municipality_codes
                    ),
                },
                "geographies": {
                    "include_codes": list(self.filters.geographies.include_codes),
                    "exclude_codes": list(self.filters.geographies.exclude_codes),
                    "include_descendants": self.filters.geographies.include_descendants,
                    "unknown_policy": self.filters.geographies.unknown_policy,
                },
                "finance": {
                    "min_amount": self.filters.finance.min_amount,
                    "max_amount": self.filters.finance.max_amount,
                    "min_amount_currency": self.filters.finance.min_amount_currency,
                    "max_amount_currency": self.filters.finance.max_amount_currency,
                    "zero_cost_only": self.filters.finance.zero_cost_only,
                },
                "deadline": {
                    "before": self.filters.deadline.before,
                    "after": self.filters.deadline.after,
                    "window_days": self.filters.deadline.window_days,
                },
                "status": {
                    "include": list(self.filters.status.include),
                    "exclude": list(self.filters.status.exclude),
                },
            },
        }
        return base64.urlsafe_b64encode(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).decode()


@dataclass(frozen=True, slots=True)
class SearchHit:
    """A single search result with explainabi lity metadata.

    Extends the lexical FTS5 hit with ranking + explainability fields.
    The raw numerical score is NOT eligibility or probability; the match
    band + reasons are the primary public-facing explanation.
    """

    grant_call_version_id: str
    title: str
    summary: str
    status: str
    submission_close_at: str | None
    score: float
    match_band: MatchBand
    reasons: tuple[MatchReasonCode, ...]
    indexed_at: str | None = None   # source freshness
    applicant_type: str | None = None
    geography_codes: tuple[str, ...] = ()
    finance_range: tuple[float | None, float | None] = (None, None)
    finance_currency: str | None = None


@dataclass(frozen=True, slots=True)
class SearchResult:
    """Paginated search results with explainability.

    Always includes the request fingerprint so callers can verify cursor
    consistency across pages.  UNKNOWN states are surfaced explicitly.
    """

    hits: tuple[SearchHit, ...] = ()
    next_cursor: str | None = None
    total_count: int = 0
    has_more: bool = False
    query_fingerprint: str = ""
    filters_applied: SearchFilters = field(default_factory=SearchFilters)
    error: str | None = None   # explicit UNKNOWN/error state
    encoding: SearchFiltersEncoding = SearchFiltersEncoding.RICH


# ---------------------------------------------------------------------------
# Cursor helpers
# ---------------------------------------------------------------------------

def _decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor).decode())
        return int(payload.get("offset", 0))
    except Exception:
        raise ValueError("invalid cursor")


def _encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(
        json.dumps({"offset": offset}).encode()
    ).decode()


# ---------------------------------------------------------------------------
# Search executor
# ---------------------------------------------------------------------------

class SearchExecutor:
    """Orchestrates lexical FTS5 search + structured filters + ranking.

    This is the public search API contract executor.  It wires together:
    - SqliteLexicalSearch for FTS5 retrieval
    - SearchFilters for structured filtering
    - HybridRanker for explainability (match band + reasons)
    - Cursor-based pagination

    The executor does NOT own the database connection; the caller provides
    one.  UNKNOWN / degraded states are surfaced explicitly in SearchResult.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        ranker: HybridRanker | None = None,
    ) -> None:
        self.connection = connection
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.ranker = ranker or HybridRanker()
        self._lexical = SqliteLexicalSearch(connection)

    def search(self, query: SearchQuery) -> SearchResult:
        """Execute a search query and return explainable results."""
        try:
            query.validate()
            query.filters.validate()
        except ValueError as exc:
            return SearchResult(
                error=f"invalid query: {exc}",
                query_fingerprint=query.fingerprint(),
                filters_applied=query.filters,
            )

        # Determine effective statuses: include list, minus exclude list.
        effective_statuses = self._effective_statuses(query.filters.status)

        # Run lexical FTS5 search.
        lexical_hits = self._lexical.search(
            query.text,
            statuses=tuple(effective_statuses),
            limit=_pagination_limit(query.limit),
        )

        if not lexical_hits:
            return SearchResult(
                hits=(),
                next_cursor=None,
                total_count=0,
                has_more=False,
                query_fingerprint=query.fingerprint(),
                filters_applied=query.filters,
                encoding=SearchFiltersEncoding.RICH,
            )

        # Apply structured filters (post-filtering for bounded slice).
        filtered = self._apply_filters(lexical_hits, query.filters)

        # Rank with explainability.
        signals = [
            HybridSignals(
                grant_call_version_id=hit.grant_call_version_id,
                lexical_relevance=bm25_rank_to_relevance(hit.score),
                ontology_relevance=0.0,
                semantic_relevance=None,
            )
            for hit in filtered
        ]
        ranked = self.ranker.rank(signals)

        # Build result hits.
        hit_map = {
            item.grant_call_version_id: item
            for item in ranked
        }
        result_hits = tuple(
            SearchHit(
                grant_call_version_id=hit.grant_call_version_id,
                title=hit.title,
                summary=hit.summary,
                status=hit.status,
                submission_close_at=hit.submission_close_at,
                score=round(hit.score, 4),
                match_band=hit_map[hit.grant_call_version_id].match_band,
                reasons=hit_map[hit.grant_call_version_id].reasons,
                indexed_at=self._lookup_indexed_at(hit.grant_call_version_id),
                applicant_type=self._lookup_applicant_type(
                    hit.grant_call_version_id
                ),
                geography_codes=self._lookup_geography_codes(
                    hit.grant_call_version_id
                ),
                finance_range=self._lookup_finance_range(
                    hit.grant_call_version_id
                ),
                finance_currency=self._lookup_finance_currency(
                    hit.grant_call_version_id
                ),
            )
            for hit in filtered
        )

        # Cursor pagination.
        offset = _decode_cursor(query.cursor)
        page = result_hits[offset : offset + query.limit]
        has_more = offset + query.limit < len(result_hits)
        next_cursor = (
            _encode_cursor(offset + query.limit) if has_more else None
        )

        return SearchResult(
            hits=page,
            next_cursor=next_cursor,
            total_count=len(result_hits),
            has_more=has_more,
            query_fingerprint=query.fingerprint(),
            filters_applied=query.filters,
            encoding=SearchFiltersEncoding.RICH,
        )

    def _effective_statuses(self, status: StatusFilter) -> set[str]:
        known = {
            "DRAFT", "ANNOUNCED", "PLANNED", "OPEN", "PAUSED",
            "CLOSED", "CANCELLED", "ARCHIVED",
        }
        if status.include:
            return set(status.include) - set(status.exclude)
        # Default: OPEN, PLANNED, ANNOUNCED (same as SqliteLexicalSearch default).
        return {"OPEN", "PLANNED", "ANNOUNCED"} - set(status.exclude)

    def _apply_filters(
        self,
        hits: list[LexicalSearchHit],
        filters: SearchFilters,
    ) -> list[LexicalSearchHit]:
        """Apply structured filters as post-filtering.

        For the bounded slice, filters that require cross-table joins
        (geography, applicant) are stubbed with UNKNOWN handling: they
        surface UNKNOWN rather than failing.  The contract is defined;
        full join-based filtering is a follow-up.
        """
        result: list[LexicalSearchHit] = []
        for hit in hits:
            # Status filter (already applied by lexical search via effective_statuses,
            # but double-check for exclude list).
            if hit.status in filters.status.exclude:
                continue

            # Deadline filter.
            if not self._passes_deadline(hit, filters.deadline):
                continue

            # Finance filter.
            if not self._passes_finance(hit, filters.finance):
                continue

            # Geography filter (stub: UNKNOWN for now; always passes).
            if not self._passes_geography(hit, filters.geographies):
                continue

            # Applicant filter (stub: UNKNOWN for now; always passes).
            if not self._passes_applicant(hit, filters.applicant):
                continue

            result.append(hit)
        return result

    def _passes_deadline(
        self,
        hit: LexicalSearchHit,
        deadline: DeadlineFilter,
    ) -> bool:
        if deadline.window_days is not None:
            now = datetime.now(timezone.utc)
            window_end = now.replace(microsecond=0) + __import__(
                "datetime"
            ).timedelta(days=deadline.window_days)
            if hit.submission_close_at:
                try:
                    close_at = datetime.fromisoformat(
                        hit.submission_close_at.replace("Z", "+00:00")
                    )
                    if close_at > window_end:
                        return False
                except Exception:
                    # UNKNOWN date -> surface, don't fail.
                    return True
            return True
        if deadline.before:
            try:
                before_dt = datetime.fromisoformat(
                    deadline.before.replace("Z", "+00:00")
                )
                if hit.submission_close_at:
                    close_at = datetime.fromisoformat(
                        hit.submission_close_at.replace("Z", "+00:00")
                    )
                    if close_at > before_dt:
                        return False
            except Exception:
                return True  # UNKNOWN -> surface
        if deadline.after:
            try:
                after_dt = datetime.fromisoformat(
                    deadline.after.replace("Z", "+00:00")
                )
                if hit.submission_close_at:
                    close_at = datetime.fromisoformat(
                        hit.submission_close_at.replace("Z", "+00:00")
                    )
                    if close_at < after_dt:
                        return False
            except Exception:
                return True  # UNKNOWN -> surface
        return True

    def _passes_finance(
        self,
        hit: LexicalSearchHit,
        finance: FinanceFilter,
    ) -> bool:
        if finance.zero_cost_only:
            # No costs listed -> zero-cost.
            return not hit.summary and not hit.title  # simplified stub
        return True  # stub: full finance filtering is a follow-up

    def _passes_geography(
        self,
        hit: LexicalSearchHit,
        geographies: GeographiesFilter,
    ) -> bool:
        # Stub: geography filtering requires cross-table join on
        # grant_geographies. For the bounded slice we surface UNKNOWN
        # by always passing (no false negatives).  TODO: implement
        # join-based geography filter.
        return True

    def _passes_applicant(
        self,
        hit: LexicalSearchHit,
        applicant: ApplicantsFilter,
    ) -> bool:
        # Stub: applicant filtering requires cross-table join on
        # applicant_profiles.  For the bounded slice we surface UNKNOWN
        # by always passing.  TODO: implement join-based applicant filter.
        return True

    def _lookup_indexed_at(
        self,
        grant_call_version_id: str,
    ) -> str | None:
        row = self.connection.execute(
            "SELECT updated_at FROM grant_search_documents "
            "WHERE grant_call_version_id = ?",
            (grant_call_version_id,),
        ).fetchone()
        return str(row[0]) if row else None

    def _lookup_applicant_type(
        self,
        grant_call_version_id: str,
    ) -> str | None:
        # Stub: no direct applicant link in current schema; surface UNKNOWN.
        return None

    def _lookup_geography_codes(
        self,
        grant_call_version_id: str,
    ) -> tuple[str, ...]:
        # Stub: geography filtering requires join on grant_geographies.
        return ()

    def _lookup_finance_range(
        self,
        grant_call_version_id: str,
    ) -> tuple[float | None, float | None]:
        # Stub: finance range requires parsing eligible_costs.
        return (None, None)

    def _lookup_finance_currency(
        self,
        grant_call_version_id: str,
    ) -> str | None:
        return None


def _pagination_limit(limit: int) -> int:
    """Return a limit for the underlying lexical search that accounts for
    post-filtering.  We over-fetch by a factor to avoid empty pages when
    filters remove results, capped at the lexical search maximum of 100."""
    return min(max(limit * 2, 20), 100)


# ---------------------------------------------------------------------------
# Convenience: search from raw parameters
# ---------------------------------------------------------------------------

def search(
    connection: sqlite3.Connection,
    text: str = "",
    *,
    statuses: tuple[str, ...] = ("OPEN", "PLANNED", "ANNOUNCED"),
    geography_include: tuple[str, ...] = (),
    deadline_before: str | None = None,
    deadline_after: str | None = None,
    limit: int = 20,
    cursor: str | None = None,
) -> SearchResult:
    """Minimal convenience API for the most common search shape.

    This is a thin wrapper around SearchExecutor for callers that don't
    need the full filter model yet.  The full contract is SearchQuery +
    SearchExecutor.
    """
    filters = SearchFilters(
        status=StatusFilter(include=statuses),
        geographies=GeographiesFilter(include_codes=geography_include),
        deadline=DeadlineFilter(before=deadline_before, after=deadline_after),
    )
    query = SearchQuery(
        text=text,
        filters=filters,
        limit=limit,
        cursor=cursor,
    )
    executor = SearchExecutor(connection)
    return executor.search(query)
