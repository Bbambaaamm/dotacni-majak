import json
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for rel in (
    ("packages", "watches", "src"),
    ("packages", "search", "src"),
    ("packages", "eligibility", "src"),
    ("packages", "finance", "src"),
):
    sys.path.insert(0, str(ROOT / Path(*rel)))

from dotacni_majak_eligibility import EligibilityStatus
from dotacni_majak_finance import FinanceStatus
from dotacni_majak_search import MatchBand, MatchReasonCode, RankedGrantMatch
from dotacni_majak_watches import (
    CandidateEvaluation,
    ProjectWatch,
    ProjectWatchMatcher,
    SqliteWatchMatchRepository,
    SqliteWatchRepository,
    WatchMatch,
    WatchMatchAction,
    WatchMatchStatus,
)

T0 = datetime(2026, 9, 24, 8, 0, tzinfo=timezone.utc)


def migrated_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    for path in sorted((ROOT / "migrations").glob("*.sql")):
        conn.executescript(path.read_text(encoding="utf-8"))
    return conn


def insert_minimal_grant_data(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO providers (id, name, short_name, provider_type, ico, country_code, official_url) VALUES (?,?,?,?,?,?,?)",
        ("p1", "Test Provider", "TP", "NATIONAL", "12345678", "CZ", "https://example.com"),
    )
    conn.execute(
        "INSERT INTO programmes (id, provider_id, code, name, funding_origin, currency_default, valid_from, valid_to, official_url) VALUES (?,?,?,?,?,?,?,?,?)",
        ("pr1", "p1", "TEST", "Test Programme", "CZ_NATIONAL", "CZK", None, None, None),
    )
    conn.execute(
        "INSERT INTO projects (id, applicant_profile_id, title, natural_language_intent, location_id, estimated_total_budget_minor, currency_code, desired_grant_amount_minor, max_own_contribution_bps, max_own_contribution_amount_minor, planned_start, planned_end, investment_type, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("p1", None, "Test Project", "Chci hledat dotační příležitosti", None, None, "CZK", None, None, None, None, None, None, "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO projects (id, applicant_profile_id, title, natural_language_intent, location_id, estimated_total_budget_minor, currency_code, desired_grant_amount_minor, max_own_contribution_bps, max_own_contribution_amount_minor, planned_start, planned_end, investment_type, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("p2", None, "Test Project 2", "Další projekt", None, None, "CZK", None, None, None, None, None, None, "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO projects (id, applicant_profile_id, title, natural_language_intent, location_id, estimated_total_budget_minor, currency_code, desired_grant_amount_minor, max_own_contribution_bps, max_own_contribution_amount_minor, planned_start, planned_end, investment_type, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("p3", None, "Test Project 3", "Třetí projekt", None, None, "CZK", None, None, None, None, None, None, "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO grant_calls (id, programme_id, canonical_code, canonical_slug, current_version_id, current_status, current_title, first_seen_at, first_published_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("g1", "pr1", "TEST-2024", "test-2024", "v1", "OPEN", "Test Grant", "2024-01-01T00:00:00Z", None, "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO grant_calls (id, programme_id, canonical_code, canonical_slug, current_version_id, current_status, current_title, first_seen_at, first_published_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("g2", "pr1", "TEST-2025", "test-2025", "v2", "OPEN", "Test Grant 2025", "2025-01-01T00:00:00Z", None, "2025-01-01T00:00:00Z", "2025-01-01T00:00:00Z"),
    )
    conn.execute(
        """INSERT INTO grant_call_versions (id, grant_call_id, version_number, captured_at, effective_from, effective_to, title, summary, status, published_at, submission_open_at, submission_close_at, application_url, official_detail_url, currency_code, normalization_version, content_hash, verification_status, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("v1", "g1", 1, "2024-01-01T00:00:00Z", None, None, "Test Grant", None, "OPEN", None, None, None, None, None, "CZK", None, None, "AUTO_EXTRACTED", "2024-01-01T00:00:00Z"),
    )
    conn.execute(
        """INSERT INTO grant_call_versions (id, grant_call_id, version_number, captured_at, effective_from, effective_to, title, summary, status, published_at, submission_open_at, submission_close_at, application_url, official_detail_url, currency_code, normalization_version, content_hash, verification_status, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("v2", "g2", 1, "2025-01-01T00:00:00Z", None, None, "Test Grant 2025", None, "OPEN", None, None, None, None, None, "CZK", None, None, "AUTO_EXTRACTED", "2025-01-01T00:00:00Z"),
    )
    conn.commit()


def candidate(
    *,
    version="v1",
    call="g1",
    band=MatchBand.VERY_GOOD,
    eligibility=EligibilityStatus.ELIGIBLE,
    finance=FinanceStatus.COMPLETE,
):
    return CandidateEvaluation(
        grant_call_id=call,
        grant_call_version_id=version,
        relevance=RankedGrantMatch(
            grant_call_version_id=version,
            relevance_score=0.91 if band is MatchBand.VERY_GOOD else 0.55,
            match_band=band,
            reasons=(MatchReasonCode.ONTOLOGY_MATCH,),
        ),
        eligibility_status=eligibility,
        finance_status=finance,
    )


# ---------------------------------------------------------------------------
# SqliteWatchRepository tests
# ---------------------------------------------------------------------------

class SqliteWatchRepositoryTest(unittest.TestCase):
    def setUp(self):
        self.conn = migrated_connection()
        insert_minimal_grant_data(self.conn)
        self.repo = SqliteWatchRepository(self.conn, clock=lambda: T0)

    def test_save_and_get_project_watch(self):
        watch = ProjectWatch(id="w1", project_id="p1")
        self.repo.save_project_watch(watch)
        got = self.repo.get_project_watch("w1")
        self.assertIsNotNone(got)
        self.assertEqual(got.id, "w1")
        self.assertEqual(got.project_id, "p1")
        self.assertEqual(got.minimum_match_band, MatchBand.POSSIBLE)
        self.assertTrue(got.enabled)

    def test_save_idempotent(self):
        watch = ProjectWatch(id="w1", project_id="p1", minimum_match_band=MatchBand.VERY_GOOD)
        self.repo.save_project_watch(watch)
        got = self.repo.get_project_watch("w1")
        self.assertEqual(got.minimum_match_band, MatchBand.VERY_GOOD)

        # Overwrite with different settings — update, not duplicate
        watch2 = ProjectWatch(id="w1", project_id="p1", minimum_match_band=MatchBand.WEAK, enabled=False)
        self.repo.save_project_watch(watch2)
        got2 = self.repo.get_project_watch("w1")
        self.assertEqual(got2.minimum_match_band, MatchBand.WEAK)
        self.assertFalse(got2.enabled)

    def test_list_project_watches(self):
        self.repo.save_project_watch(ProjectWatch(id="w1", project_id="p1"))
        self.repo.save_project_watch(ProjectWatch(id="w2", project_id="p2"))
        self.repo.save_project_watch(ProjectWatch(id="w3", project_id="p3", enabled=False))
        watches = self.repo.list_project_watches()
        self.assertEqual(len(watches), 2)
        self.assertIn(ProjectWatch(id="w1", project_id="p1"), watches)
        self.assertIn(ProjectWatch(id="w2", project_id="p2"), watches)

    def test_get_nonexistent_returns_none(self):
        self.assertIsNone(self.repo.get_project_watch("no-such-watch"))

    def test_set_enabled(self):
        self.repo.save_project_watch(ProjectWatch(id="w1", project_id="p1", enabled=True))
        self.repo.set_enabled("w1", False)
        got = self.repo.get_project_watch("w1")
        self.assertFalse(got.enabled)

        self.repo.set_enabled("w1", True)
        got = self.repo.get_project_watch("w1")
        self.assertTrue(got.enabled)

    def test_set_enabled_nonexistent_is_noop(self):
        # Should not raise — UPDATE with no matching row is fine
        self.repo.set_enabled("no-such-watch", False)
        self.assertIsNone(self.repo.get_project_watch("no-such-watch"))

    def test_delete(self):
        self.repo.save_project_watch(ProjectWatch(id="w1", project_id="p1"))
        self.repo.delete("w1")
        self.assertIsNone(self.repo.get_project_watch("w1"))

    def test_delete_nonexistent_is_noop(self):
        self.repo.delete("no-such-watch")  # should not raise

    def test_get_by_user_id(self):
        self.repo.save_project_watch(ProjectWatch(id="w1", project_id="p1"), user_id="u1")
        self.repo.save_project_watch(ProjectWatch(id="w2", project_id="p2"), user_id="u1")
        self.repo.save_project_watch(ProjectWatch(id="w3", project_id="p3"), user_id="u2")
        by_u1 = self.repo.get_by_user_id("u1")
        self.assertEqual(len(by_u1), 2)
        self.assertEqual({w.id for w in by_u1}, {"w1", "w2"})

    def test_get_by_user_id_empty_for_unknown_user(self):
        self.assertEqual(self.repo.get_by_user_id("no-such-user"), [])

    def test_anonymous_watch_has_no_user_id(self):
        self.repo.save_project_watch(ProjectWatch(id="w1", project_id="p1"))
        self.repo.save_project_watch(ProjectWatch(id="w2", project_id="p2"))
        # No user_id — should not appear in user-scoped queries
        self.assertEqual(self.repo.get_by_user_id(None), [])
        # But is visible in project watch list
        watches = self.repo.list_project_watches()
        self.assertIn(ProjectWatch(id="w1", project_id="p1"), watches)

    def test_filter_json_persisted(self):
        self.repo.save_project_watch(
            ProjectWatch(id="w1", project_id="p1"),
            filter_json=json.dumps({"keywords": ["sport", "infrastruktura"]}),
        )
        row = self.conn.execute(
            "SELECT filter_json FROM watches WHERE id = ?", ("w1",)
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(json.loads(row[0]), {"keywords": ["sport", "infrastruktura"]})

    def test_save_with_custom_clock(self):
        repo = SqliteWatchRepository(self.conn, clock=lambda: T0)
        repo.save_project_watch(ProjectWatch(id="w1", project_id="p1"))
        row = self.conn.execute(
            "SELECT created_at, updated_at FROM watches WHERE id = ?", ("w1",)
        ).fetchone()
        self.assertEqual(row[0], "2026-09-24T08:00:00.000Z")
        self.assertEqual(row[1], "2026-09-24T08:00:00.000Z")


# ---------------------------------------------------------------------------
# SqliteWatchMatchRepository tests
# ---------------------------------------------------------------------------

class SqliteWatchMatchRepositoryTest(unittest.TestCase):
    def setUp(self):
        self.conn = migrated_connection()
        insert_minimal_grant_data(self.conn)
        # Create a watch row so match FK (watch_id -> watches.id) works.
        watch_repo = SqliteWatchRepository(self.conn, clock=lambda: T0)
        watch_repo.save_project_watch(ProjectWatch(id="w1", project_id="p1"))
        self.repo = SqliteWatchMatchRepository(self.conn, clock=lambda: T0)

    def _make_match(self, **kwargs):
        defaults = dict(
            id="m1",
            watch_id="w1",
            project_id="p1",
            grant_call_id="g1",
            grant_call_version_id="v1",
            status=WatchMatchStatus.MATCHED,
            match_band=MatchBand.VERY_GOOD,
            relevance_score=0.91,
            reason_codes=(MatchReasonCode.ONTOLOGY_MATCH,),
            notification_candidate=True,
            dedupe_key="watch:w1:call:g1:version:v1:status:MATCHED",
        )
        defaults.update(kwargs)
        return WatchMatch(**defaults)

    def test_save_and_latest(self):
        match = self._make_match()
        self.repo.save(match)
        latest = self.repo.latest("w1", "g1")
        self.assertIsNotNone(latest)
        self.assertEqual(latest.id, "m1")
        self.assertEqual(latest.status, WatchMatchStatus.MATCHED)
        self.assertEqual(latest.match_band, MatchBand.VERY_GOOD)
        self.assertAlmostEqual(latest.relevance_score, 0.91)
        self.assertTrue(latest.notification_candidate)

    def test_latest_none_for_unknown_pair(self):
        self.assertIsNone(self.repo.latest("w1", "g1"))

    def test_save_idempotent_dedupe_key(self):
        match = self._make_match()
        self.repo.save(match)
        # Same dedupe_key — second save is a no-op (IntegrityError caught)
        self.repo.save(match)
        latest = self.repo.latest("w1", "g1")
        self.assertIsNotNone(latest)
        self.assertEqual(latest.id, "m1")

    def test_new_version_creates_new_match(self):
        match_v1 = self._make_match(dedupe_key="watch:w1:call:g1:version:v1:status:MATCHED", id="m1")
        match_v2 = self._make_match(
            id="m2",
            grant_call_version_id="v2",
            dedupe_key="watch:w1:call:g1:version:v2:status:MATCHED",
        )
        self.repo.save(match_v1)
        self.repo.save(match_v2)
        latest = self.repo.latest("w1", "g1")
        self.assertEqual(latest.id, "m2")  # most recent by updated_at
        self.assertEqual(latest.grant_call_version_id, "v2")

    def test_multiple_matches_different_calls(self):
        match_a = self._make_match(id="m_a", grant_call_id="g1", dedupe_key="watch:w1:call:g1:version:v1:status:MATCHED")
        match_b = self._make_match(id="m_b", grant_call_id="g2", dedupe_key="watch:w1:call:g2:version:v1:status:MATCHED")
        self.repo.save(match_a)
        self.repo.save(match_b)
        self.assertIsNotNone(self.repo.latest("w1", "g1"))
        self.assertIsNotNone(self.repo.latest("w1", "g2"))
        self.assertIsNone(self.repo.latest("w1", "g3"))

    def test_persisted_match_round_trip_through_matcher(self):
        """Verify that a SqliteWatchMatchRepository can replace the in-memory one."""
        watch = ProjectWatch(id="w1", project_id="p1")
        repo = SqliteWatchMatchRepository(self.conn, clock=lambda: T0)
        matcher = ProjectWatchMatcher(repository=repo)

        # First evaluation — CREATED
        result1 = matcher.reevaluate(watch, candidate())
        self.assertEqual(result1.action, WatchMatchAction.CREATED)
        self.assertEqual(result1.match.status, WatchMatchStatus.MATCHED)

        # Second evaluation with same candidate — UNCHANGED (dedupe)
        result2 = matcher.reevaluate(watch, candidate())
        self.assertEqual(result2.action, WatchMatchAction.UNCHANGED)
        self.assertEqual(result2.match.id, result1.match.id)

    def test_persists_reason_codes_correctly(self):
        match = self._make_match(reason_codes=(MatchReasonCode.ONTOLOGY_MATCH, "EXTRA_REASON"))
        self.repo.save(match)
        latest = self.repo.latest("w1", "g1")
        self.assertIn("ONTOLOGY_MATCH", latest.reason_codes)
        self.assertIn("EXTRA_REASON", latest.reason_codes)

    def test_custom_clock_persisted(self):
        repo = SqliteWatchMatchRepository(self.conn, clock=lambda: T0)
        match = self._make_match(id="m_clock")
        repo.save(match)
        row = self.conn.execute(
            "SELECT created_at, updated_at FROM watch_matches WHERE id = ?", ("m_clock",)
        ).fetchone()
        self.assertEqual(row[0], "2026-09-24T08:00:00.000Z")
        self.assertEqual(row[1], "2026-09-24T08:00:00.000Z")


if __name__ == "__main__":
    unittest.main()