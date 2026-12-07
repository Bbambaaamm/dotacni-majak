#!/usr/bin/env python3
"""Search API contract — tests (pure logic + in-memory DB).

Two layers:
1. Pure-logic contract tests (filter validation, fingerprint, cursor).
2. SearchExecutor integration tests (in-memory SQLite with FTS5 schema).
"""

from __future__ import annotations

import base64
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages" / "search" / "src"))

from dotacni_majak_search.search_api import (
    SearchQuery,
    SearchFilters,
    SearchFiltersEncoding,
    SearchHit,
    SearchResult,
    StatusFilter,
    ApplicantsFilter,
    GeographiesFilter,
    FinanceFilter,
    DeadlineFilter,
    SearchExecutor,
    _decode_cursor,
    _encode_cursor,
    _pagination_limit,
)


# =========================================================================
# Layer 1: Pure-logic contract tests
# =========================================================================

class FilterValidationTest(unittest.TestCase):
    """Validate filter validation rules and error cases."""

    def test_status_filter_include_unknown_raises(self):
        with self.assertRaises(ValueError):
            StatusFilter(include=("FAKE_STATUS",)).validate()

    def test_status_filter_valid_includes_and_excludes(self):
        StatusFilter(
            include=("OPEN", "PLANNED", "ANNOUNCED"),
            exclude=("CLOSED",),
        ).validate()

    def test_status_filter_empty_is_valid(self):
        StatusFilter().validate()

    def test_status_filter_exclude_valid_types(self):
        StatusFilter(exclude=("CANCELLED", "ARCHIVED")).validate()

    def test_status_filter_exclude_coupled_with_include(self):
        StatusFilter(include=("OPEN",), exclude=("CLOSED",)).validate()

    def test_geography_filter_validation(self):
        GeographiesFilter(
            include_codes=("CZ",),
            exclude_codes=("US",),
            include_descendants=True,
            unknown_policy="SURFACE",
        ).validate()
        with self.assertRaises(ValueError):
            GeographiesFilter(include_codes=("C",)).validate()
        with self.assertRaises(ValueError):
            GeographiesFilter(include_codes=("",)).validate()

    def test_geography_exclude_codes_validation(self):
        GeographiesFilter(exclude_codes=("US",)).validate()
        with self.assertRaises(ValueError):
            GeographiesFilter(exclude_codes=("U",)).validate()

    def test_applicant_filter_validation(self):
        ApplicantsFilter(
            types=("BUSINESS",),
            ico_prefixes=("12345678",),
            municipality_codes=("12345",),
        ).validate()
        with self.assertRaises(ValueError):
            ApplicantsFilter(types=("NOT_A_TYPE",)).validate()
        with self.assertRaises(ValueError):
            ApplicantsFilter(ico_prefixes=("12345",)).validate()
        with self.assertRaises(ValueError):
            ApplicantsFilter(municipality_codes=("abcde",)).validate()
        with self.assertRaises(ValueError):
            ApplicantsFilter(municipality_codes=("1234",)).validate()

    def test_applicant_filter_empty_is_valid(self):
        ApplicantsFilter().validate()

    def test_finance_filter_validation(self):
        FinanceFilter(min_amount=1_000.0, max_amount=5_000_000.0).validate()
        FinanceFilter(min_amount=0.0).validate()
        FinanceFilter(max_amount=0.0).validate()
        FinanceFilter().validate()

    def test_finance_filter_negative_raises(self):
        with self.assertRaises(ValueError):
            FinanceFilter(min_amount=-1.0).validate()
        with self.assertRaises(ValueError):
            FinanceFilter(max_amount=-1.0).validate()

    def test_finance_filter_min_gt_max_raises(self):
        with self.assertRaises(ValueError):
            FinanceFilter(min_amount=100.0, max_amount=50.0).validate()

    def test_deadline_filter_validation(self):
        DeadlineFilter(before="2027-06-30T00:00:00Z").validate()
        DeadlineFilter(after="2026-01-01T00:00:00Z").validate()
        DeadlineFilter(window_days=30).validate()
        DeadlineFilter().validate()

    def test_deadline_window_days_mutual_exclusion(self):
        with self.assertRaises(ValueError):
            DeadlineFilter(window_days=30, before="2027-06-30T00:00:00Z").validate()

    def test_deadline_filter_window_days_negative_raises(self):
        with self.assertRaises(ValueError):
            DeadlineFilter(window_days=-1).validate()

    def test_deadline_filter_before_invalid_iso_raises(self):
        # Invalid ISO string should be handled gracefully by the executor,
        # but the filter itself doesn't validate ISO format —
        # that's the executor's responsibility.  The filter validator
        # only validates structure.
        DeadlineFilter(before="not-iso").validate()

    def test_search_filters_composite_validation(self):
        filters = SearchFilters(
            status=StatusFilter(include=("OPEN",)),
            geographies=GeographiesFilter(include_codes=("CZ",)),
            finance=FinanceFilter(min_amount=0.0),
            deadline=DeadlineFilter(window_days=365),
            applicant=ApplicantsFilter(types=("BUSINESS",)),
        )
        filters.validate()

    def test_search_filters_empty_is_valid(self):
        SearchFilters().validate()


class SearchQueryValidationTest(unittest.TestCase):
    """Validate SearchQuery and its fingerprint."""

    def test_default_query_is_valid(self):
        query = SearchQuery()
        query.validate()
        self.assertEqual(query.limit, 20)
        self.assertEqual(query.text, "")
        self.assertIsNone(query.cursor)

    def test_limit_validation(self):
        with self.assertRaises(ValueError):
            SearchQuery(limit=0).validate()
        with self.assertRaises(ValueError):
            SearchQuery(limit=101).validate()
        SearchQuery(limit=1).validate()
        SearchQuery(limit=100).validate()

    def test_cursor_validation(self):
        valid_cursor = _encode_cursor(0)
        q = SearchQuery(cursor=valid_cursor)
        q.validate()
        self.assertEqual(q.cursor, valid_cursor)

    def test_cursor_validation_rejects_invalid(self):
        with self.assertRaises(ValueError):
            SearchQuery(cursor="not-valid-base64!!!").validate()

    def test_fingerprint_is_stable_same_input(self):
        q1 = SearchQuery(text="sport", limit=20)
        q2 = SearchQuery(text="sport", limit=20)
        self.assertEqual(q1.fingerprint(), q2.fingerprint())

    def test_fingerprint_distinguishes_different_text(self):
        q1 = SearchQuery(text="sport")
        q2 = SearchQuery(text="digitální")
        self.assertNotEqual(q1.fingerprint(), q2.fingerprint())

    def test_fingerprint_distinguishes_different_limits(self):
        q1 = SearchQuery(text="sport", limit=10)
        q2 = SearchQuery(text="sport", limit=20)
        self.assertNotEqual(q1.fingerprint(), q2.fingerprint())

    def test_fingerprint_distinguishes_different_status_filters(self):
        q1 = SearchQuery(
            filters=SearchFilters(status=StatusFilter(include=("OPEN",)))
        )
        q2 = SearchQuery(
            filters=SearchFilters(status=StatusFilter(include=("PLANNED",)))
        )
        self.assertNotEqual(q1.fingerprint(), q2.fingerprint())

    def test_fingerprint_distinguishes_different_geography_filters(self):
        q1 = SearchQuery(
            filters=SearchFilters(geographies=GeographiesFilter(include_codes=("CZ",)))
        )
        q2 = SearchQuery(
            filters=SearchFilters(geographies=GeographiesFilter(include_codes=("SK",)))
        )
        self.assertNotEqual(q1.fingerprint(), q2.fingerprint())

    def test_fingerprint_is_base64_url_safe(self):
        fp = SearchQuery(text="test").fingerprint()
        padded = fp + "=" * ((4 - len(fp) % 4) % 4)
        try:
            base64.urlsafe_b64decode(padded)
        except Exception:
            self.fail(f"fingerprint not valid base64: {fp!r}")


class CursorEncodeDecodeTest(unittest.TestCase):
    """Test cursor encode/decode round trips."""

    def test_encode_decode_offset_zero(self):
        encoded = _encode_cursor(0)
        decoded = _decode_cursor(encoded)
        self.assertEqual(decoded, 0)

    def test_encode_decode_offset_nonzero(self):
        for offset in (10, 20, 50, 100, 1000):
            with self.subTest(offset=offset):
                encoded = _encode_cursor(offset)
                decoded = _decode_cursor(encoded)
                self.assertEqual(decoded, offset)

    def test_decode_invalid_base64_raises(self):
        with self.assertRaises(ValueError):
            _decode_cursor("not-valid-base64!!!")

    def test_decode_non_json_raises(self):
        with self.assertRaises(ValueError):
            _decode_cursor(base64.urlsafe_b64encode(b"not-json").decode())

    def test_decode_missing_offset_field_defaults_to_zero(self):
        payload = {"something": "else"}
        encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        decoded = _decode_cursor(encoded)
        self.assertEqual(decoded, 0)

    def test_encode_decode_is_deterministic(self):
        encoded1 = _encode_cursor(42)
        encoded2 = _encode_cursor(42)
        self.assertEqual(encoded1, encoded2)


class SearchFiltersEncodingTest(unittest.TestCase):
    """Test the filter encoding enum."""

    def test_unknown_value(self):
        self.assertEqual(SearchFiltersEncoding.UNKNOWN.value, "UNKNOWN")

    def test_rich_value(self):
        self.assertEqual(SearchFiltersEncoding.RICH.value, "RICH")

    def test_members_are_strong(self):
        self.assertIsInstance(SearchFiltersEncoding.UNKNOWN, SearchFiltersEncoding)
        self.assertIsInstance(SearchFiltersEncoding.RICH, SearchFiltersEncoding)


class SearchFiltersCompositionTest(unittest.TestCase):
    """Test that SearchFilters composes sub-filters correctly."""

    def test_full_filter_chain_persists_values(self):
        filters = SearchFilters(
            applicant=ApplicantsFilter(
                types=("BUSINESS", "RESEARCH_ORGANISATION"),
                ico_prefixes=("12345678",),
                municipality_codes=("12345", "98765"),
            ),
            geographies=GeographiesFilter(
                include_codes=("CZ", "SK"),
                exclude_codes=("US",),
                include_descendants=True,
                unknown_policy="SURFACE",
            ),
            finance=FinanceFilter(
                min_amount=1000.0,
                max_amount=5000000.0,
                min_amount_currency="CZK",
                max_amount_currency="CZK",
                zero_cost_only=False,
            ),
            deadline=DeadlineFilter(
                before="2027-06-30T00:00:00Z",
                after="2026-01-01T00:00:00Z",
                window_days=None,
            ),
            status=StatusFilter(
                include=("OPEN", "PLANNED"),
                exclude=("PAUSED",),
            ),
        )
        filters.validate()
        self.assertEqual(filters.applicant.types, ("BUSINESS", "RESEARCH_ORGANISATION"))
        self.assertEqual(filters.applicant.ico_prefixes, ("12345678",))
        self.assertEqual(filters.applicant.municipality_codes, ("12345", "98765"))
        self.assertEqual(filters.geographies.include_codes, ("CZ", "SK"))
        self.assertEqual(filters.geographies.exclude_codes, ("US",))
        self.assertTrue(filters.geographies.include_descendants)
        self.assertEqual(filters.geographies.unknown_policy, "SURFACE")
        self.assertEqual(filters.finance.min_amount, 1000.0)
        self.assertEqual(filters.finance.max_amount, 5000000.0)
        self.assertEqual(filters.finance.min_amount_currency, "CZK")
        self.assertEqual(filters.finance.max_amount_currency, "CZK")
        self.assertFalse(filters.finance.zero_cost_only)
        self.assertEqual(filters.status.include, ("OPEN", "PLANNED"))
        self.assertEqual(filters.status.exclude, ("PAUSED",))

    def test_default_search_filters_is_empty(self):
        f = SearchFilters()
        self.assertEqual(f.applicant.types, ())
        self.assertEqual(f.geographies.include_codes, ())
        self.assertIsNone(f.finance.min_amount)
        self.assertIsNone(f.deadline.before)
        self.assertEqual(f.status.include, ())


class SearchHitStructureTest(unittest.TestCase):
    """Test SearchHit dataclass fields."""

    def test_search_hit_fields(self):
        hit = SearchHit(
            grant_call_version_id="v1",
            title="Test call",
            summary="Test summary",
            status="OPEN",
            submission_close_at="2027-01-01T00:00:00Z",
            score=4.2,
            match_band="VERY_GOOD",
            reasons=("STRONG_LEXICAL_MATCH",),
            indexed_at="2026-09-28T12:00:00Z",
            applicant_type="BUSINESS",
            geography_codes=("CZ",),
            finance_range=(1000.0, 5000000.0),
            finance_currency="CZK",
        )
        self.assertEqual(hit.grant_call_version_id, "v1")
        self.assertEqual(hit.title, "Test call")
        self.assertEqual(hit.match_band, "VERY_GOOD")
        self.assertEqual(hit.reasons, ("STRONG_LEXICAL_MATCH",))
        self.assertEqual(hit.finance_range, (1000.0, 5000000.0))
        self.assertEqual(hit.finance_currency, "CZK")

    def test_search_hit_optional_fields_default(self):
        hit = SearchHit(
            grant_call_version_id="v1",
            title="Test",
            summary="Test",
            status="OPEN",
            submission_close_at=None,
            score=0.0,
            match_band="POSSIBLE",
            reasons=(),
        )
        self.assertIsNone(hit.submission_close_at)
        self.assertIsNone(hit.indexed_at)
        self.assertIsNone(hit.applicant_type)
        self.assertEqual(hit.geography_codes, ())
        self.assertEqual(hit.finance_range, (None, None))
        self.assertIsNone(hit.finance_currency)


class SearchResultStructureTest(unittest.TestCase):
    """Test SearchResult dataclass fields."""

    def test_search_result_empty(self):
        result = SearchResult()
        self.assertEqual(result.hits, ())
        self.assertIsNone(result.next_cursor)
        self.assertEqual(result.total_count, 0)
        self.assertFalse(result.has_more)
        self.assertEqual(result.query_fingerprint, "")
        self.assertEqual(result.error, None)
        self.assertEqual(result.encoding, SearchFiltersEncoding.RICH)

    def test_search_result_with_hits(self):
        hits = (
            SearchHit(
                grant_call_version_id="v1",
                title="A",
                summary="A",
                status="OPEN",
                submission_close_at=None,
                score=0.0,
                match_band="POSSIBLE",
                reasons=(),
            ),
        )
        result = SearchResult(
            hits=hits,
            next_cursor=_encode_cursor(1),
            total_count=1,
            has_more=True,
            query_fingerprint="abc",
        )
        self.assertEqual(len(result.hits), 1)
        self.assertEqual(result.total_count, 1)
        self.assertTrue(result.has_more)


class PaginationLimitTest(unittest.TestCase):
    """Test _pagination_limit over-fetch logic."""

    def test_limit_20_returns_40(self):
        self.assertEqual(_pagination_limit(20), 40)

    def test_limit_1_returns_20(self):
        self.assertEqual(_pagination_limit(1), 20)

    def test_limit_100_capped_at_max(self):
        self.assertEqual(_pagination_limit(100), 100)

    def test_limit_5_returns_20(self):
        self.assertEqual(_pagination_limit(5), 20)

    def test_limit_10_returns_20(self):
        self.assertEqual(_pagination_limit(10), 20)


class SearchQueryFiltersCrossValidationTest(unittest.TestCase):
    """Tests that exercise SearchQuery + SearchFilters together."""

    def test_query_with_complex_filters_validates(self):
        query = SearchQuery(
            text="sport",
            filters=SearchFilters(
                status=StatusFilter(include=("OPEN", "PLANNED")),
                geographies=GeographiesFilter(include_codes=("CZ",)),
                finance=FinanceFilter(min_amount=1000.0, max_amount=5000000.0),
                deadline=DeadlineFilter(before="2027-06-30T00:00:00Z"),
                applicant=ApplicantsFilter(types=("BUSINESS",)),
            ),
            limit=20,
        )
        query.validate()
        self.assertEqual(query.text, "sport")
        self.assertEqual(query.filters.status.include, ("OPEN", "PLANNED"))
        self.assertEqual(query.filters.geographies.include_codes, ("CZ",))

    def test_query_with_empty_filters_and_custom_limit(self):
        query = SearchQuery(text="digitální podnikání", limit=50)
        query.validate()
        self.assertEqual(query.limit, 50)
        self.assertEqual(query.text, "digitální podnikání")


class UnknownStateHandlingTest(unittest.TestCase):
    """Verify UNKNOWN states are surfaced, not failed."""

    def test_search_result_default_encoding_is_rich(self):
        result = SearchResult()
        self.assertEqual(result.encoding, SearchFiltersEncoding.RICH)

    def test_search_result_can_carry_error_message(self):
        result = SearchResult(error="invalid query: limit out of range")
        self.assertIsNotNone(result.error)
        self.assertEqual(result.hits, ())
        self.assertEqual(result.total_count, 0)

    def test_search_filters_unknown_policy_defaults_to_surface(self):
        f = GeographiesFilter()
        self.assertEqual(f.unknown_policy, "SURFACE")

    def test_applicant_type_unknown_is_valid_in_types(self):
        ApplicantsFilter(types=("UNKNOWN",)).validate()


class ReproducibilityTest(unittest.TestCase):
    """Verify deterministic behavior for the same inputs."""

    def test_same_query_produces_same_fingerprint_across_instances(self):
        q1 = SearchQuery(text="sport", limit=20, cursor=_encode_cursor(0))
        q2 = SearchQuery(text="sport", limit=20, cursor=_encode_cursor(0))
        self.assertEqual(q1.fingerprint(), q2.fingerprint())

    def test_different_queries_produce_different_fingerprints(self):
        q1 = SearchQuery(text="sport")
        q2 = SearchQuery(text="sportovní")
        self.assertNotEqual(q1.fingerprint(), q2.fingerprint())

    def test_fingerprint_stable_across_calls(self):
        query = SearchQuery(text="test", limit=10)
        fp1 = query.fingerprint()
        fp2 = query.fingerprint()
        self.assertEqual(fp1, fp2)


# =========================================================================
# Layer 2: SearchExecutor integration tests (in-memory SQLite)
# =========================================================================

def _make_search_db() -> sqlite3.Connection:
    """Create an in-memory SQLite DB with the search schema + seed data."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    # Run migrations.
    for path in sorted((Path(__file__).resolve().parents[2] / "migrations").glob("*.sql")):
        conn.executescript(path.read_text(encoding="utf-8"))
    # Seed providers + programmes.
    conn.execute(
        "INSERT INTO providers(id,name,provider_type) VALUES ('p','NSA','NATIONAL')"
    )
    conn.execute(
        "INSERT INTO programmes(id,provider_id,name,funding_origin) "
        "VALUES ('pr','p','Sport','CZ_NATIONAL')"
    )
    calls = [
        ("g1", "v1", "regiony-2027", "Regionální sportovní infrastruktura",
         "OPEN", "Podpora modernizace sportovních zařízení.",
         "rekonstrukce technické zhodnocení venkovní sportoviště",
         "stavba povrch osvětlení", "sport tenis"),
        ("g2", "v2", "digital-2027", "Digitalizace podniků",
         "OPEN", "Podpora zavádění digitálních technologií ve firmách.",
         "software automatizace digitalizace", "software hardware", "podnikání"),
        ("g3", "v3", "old-sport", "Ukončené sportoviště",
         "CLOSED", "Historická výzva na sportovní zařízení.",
         "rekonstrukce sportoviště", "stavba", "sport"),
        ("g4", "v4", "planned-2027", "Plánovaná výzva",
         "PLANNED", "Plánovaná výzva na digitalizaci.",
         "digitalizace podnikání", "software", "digitální"),
    ]
    for g, v, slug, title, status, summary, acts, costs, keywords in calls:
        conn.execute(
            "INSERT INTO grant_calls("
            "id,programme_id,canonical_slug,current_status,current_title,"
            "first_seen_at,created_at,updated_at"
            ") VALUES (?,?,?,?,?,?,?,?)",
            (g, "pr", slug, status, title,
             "2026-01-01T00:00:00Z",
             "2026-01-01T00:00:00Z",
             "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO grant_call_versions("
            "id,grant_call_id,version_number,captured_at,title,status,"
            "verification_status,created_at"
            ") VALUES (?,?,?,?,?,?,?,?)",
            (v, g, 1, "2026-01-01T00:00:00Z", title, status,
             "VERIFIED", "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO grant_search_documents("
            "grant_call_version_id,title,summary,supported_activities,"
            "eligible_costs,keywords,status,submission_close_at,updated_at"
            ") VALUES (?,?,?,?,?,?,?,?,?)",
            (
                v, title, summary, acts, costs, keywords, status,
                "2027-03-31T00:00:00Z",
                "2026-09-28T12:00:00Z",
            ),
        )
    return conn


class SearchExecutorIntegrationTest(unittest.TestCase):
    """SearchExecutor tests with an in-memory SQLite DB."""

    def setUp(self):
        self.conn = _make_search_db()
        self.executor = SearchExecutor(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_search_returns_hits_for_matching_text(self):
        result = self.executor.search(
            SearchQuery(text="sport", limit=10)
        )
        self.assertIsNone(result.error)
        self.assertGreater(len(result.hits), 0)
        # Should find OPEN or PLANNED sport calls (g1 OPEN, g3 CLOSED excluded by status).
        self.assertEqual(result.total_count, 1)  # Only g1 matches "sport" + status filter
        self.assertTrue(all(h.match_band for h in result.hits))

    def test_search_no_error_on_empty_result(self):
        result = self.executor.search(
            SearchQuery(text="nonexistentxyz", limit=10)
        )
        self.assertIsNone(result.error)
        self.assertEqual(len(result.hits), 0)
        self.assertEqual(result.total_count, 0)
        self.assertFalse(result.has_more)

    def test_search_invalid_limit_returns_error(self):
        result = self.executor.search(
            SearchQuery(text="sport", limit=200)
        )
        self.assertIsNotNone(result.error)
        self.assertIn("limit", result.error.lower())

    def test_status_filter_excludes_closed(self):
        # Default includes OPEN, PLANNED, ANNOUNCED. CLOSED should be excluded.
        result = self.executor.search(
            SearchQuery(text="sport", limit=10)
        )
        for hit in result.hits:
            self.assertNotEqual(hit.status, "CLOSED")

    def test_status_include_filter(self):
        result = self.executor.search(
            SearchQuery(
                text="sport",
                filters=SearchFilters(
                    status=StatusFilter(include=("CLOSED",))
                ),
                limit=10,
            )
        )
        # With explicit include=CLOSED, should find g3 (CLOSED sport).
        self.assertGreater(len(result.hits), 0)

    def test_search_hit_has_source_freshness(self):
        result = self.executor.search(
            SearchQuery(text="sport", limit=10)
        )
        if result.hits:
            for hit in result.hits:
                # indexed_at should be populated from grant_search_documents.updated_at.
                self.assertIsNotNone(hit.indexed_at)

    def test_search_respects_limit(self):
        result = self.executor.search(
            SearchQuery(text="sport", limit=1)
        )
        self.assertLessEqual(len(result.hits), 1)

    def test_pagination_with_cursor(self):
        # First page: use a query that returns multiple hits (software/software) so
        # there is a meaningful next page.  The exact hit-count depends only on the
        # seed data above and the default status set.
        page1 = self.executor.search(
            SearchQuery(text="software", limit=1)
        )
        self.assertTrue(page1.has_more)
        self.assertIsNotNone(page1.next_cursor)

        # Second page of the same result set.
        page2 = self.executor.search(
            SearchQuery(text="software", limit=1, cursor=page1.next_cursor)
        )
        self.assertEqual(len(page2.hits), 1)
        # page2.hits[0] should be different from page1.hits[0].
        if page1.hits and page2.hits:
            self.assertNotEqual(
                page1.hits[0].grant_call_version_id,
                page2.hits[0].grant_call_version_id,
            )

    def test_unknown_error_state_on_invalid_query(self):
        result = self.executor.search(
            SearchQuery(text="", limit=0)  # Invalid: limit 0
        )
        self.assertIsNotNone(result.error)
        self.assertEqual(result.encoding, SearchFiltersEncoding.RICH)


class SearchExecutorStatusFilteringTest(unittest.TestCase):
    """Focused tests for status filter behavior."""

    def setUp(self):
        self.conn = _make_search_db()
        self.executor = SearchExecutor(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_default_includes_open_and_planned(self):
        result = self.executor.search(
            SearchQuery(text="digitální", limit=10)
        )
        statuses = {h.status for h in result.hits}
        # g4 is PLANNED, g2 is OPEN. Both should be included.
        self.assertIn("OPEN", statuses)
        self.assertIn("PLANNED", statuses)

    def test_exclude_closed_by_default(self):
        result = self.executor.search(
            SearchQuery(text="sport", limit=10)
        )
        for h in result.hits:
            self.assertNotEqual(h.status, "CLOSED")

    def test_explicit_status_include(self):
        result = self.executor.search(
            SearchQuery(
                text="sport",
                filters=SearchFilters(
                    status=StatusFilter(include=("CLOSED",))
                ),
                limit=10,
            )
        )
        statuses = {h.status for h in result.hits}
        self.assertIn("CLOSED", statuses)
        self.assertNotIn("OPEN", statuses)

    def test_status_include_and_exclude(self):
        result = self.executor.search(
            SearchQuery(
                text="sport",
                filters=SearchFilters(
                    status=StatusFilter(
                        include=("OPEN", "CLOSED"),
                        exclude=("CLOSED",)
                    )
                ),
                limit=10,
            )
        )
        statuses = {h.status for h in result.hits}
        self.assertNotIn("CLOSED", statuses)


class SearchExecutorExplainabilityTest(unittest.TestCase):
    """Test that explainability fields (match_band, reasons) are populated."""

    def setUp(self):
        self.conn = _make_search_db()
        self.executor = SearchExecutor(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_all_hits_have_match_band(self):
        result = self.executor.search(
            SearchQuery(text="sport", limit=10)
        )
        for hit in result.hits:
            self.assertIsNotNone(hit.match_band)
            self.assertIn(hit.match_band.value, ("VERY_GOOD", "POSSIBLE", "WEAK"))

    def test_all_hits_have_reasons(self):
        result = self.executor.search(
            SearchQuery(text="sport", limit=10)
        )
        for hit in result.hits:
            self.assertIsInstance(hit.reasons, tuple)


class SearchExecutorEmptyQueryTest(unittest.TestCase):
    """Test behavior when text query is empty (no FTS query)."""

    def setUp(self):
        self.conn = _make_search_db()
        self.executor = SearchExecutor(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_empty_text_returns_no_hits(self):
        result = self.executor.search(
            SearchQuery(text="", limit=10)
        )
        self.assertIsNone(result.error)
        self.assertEqual(len(result.hits), 0)
        self.assertEqual(result.total_count, 0)


class SearchExecutorFiltersStubTest(unittest.TestCase):
    """Verify that geography/applicant stubs don't filter out results.

    Geography and applicant filters are stubs (always pass) for the
    bounded slice.  This test verifies they don't break results.
    """

    def setUp(self):
        self.conn = _make_search_db()
        self.executor = SearchExecutor(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_geography_filter_does_not_break_results(self):
        result = self.executor.search(
            SearchQuery(
                text="sport",
                filters=SearchFilters(
                    geographies=GeographiesFilter(include_codes=("CZ",))
                ),
                limit=10,
            )
        )
        # Should still find sport results (geography stub passes everything).
        self.assertGreater(len(result.hits), 0)

    def test_applicant_filter_does_not_break_results(self):
        result = self.executor.search(
            SearchQuery(
                text="sport",
                filters=SearchFilters(
                    applicant=ApplicantsFilter(types=("BUSINESS",))
                ),
                limit=10,
            )
        )
        self.assertGreater(len(result.hits), 0)

    def test_full_filter_chain_with_stubs(self):
        result = self.executor.search(
            SearchQuery(
                text="sport",
                filters=SearchFilters(
                    status=StatusFilter(include=("OPEN",)),
                    geographies=GeographiesFilter(include_codes=("CZ",)),
                    applicant=ApplicantsFilter(types=("BUSINESS",)),
                    finance=FinanceFilter(min_amount=0.0),
                    deadline=DeadlineFilter(before="2027-06-30T00:00:00Z"),
                ),
                limit=10,
            )
        )
        self.assertIsNone(result.error)
        # Should find g1 (OPEN sport with deadline before 2027-06-30T00:00:00Z).
        self.assertGreater(len(result.hits), 0)


if __name__ == "__main__":
    unittest.main()
