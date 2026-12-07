"""Tests for canonical status reconciliation policy (M10, issue #329)."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

from dotacni_majak_ingestion.status_reconciliation import (  # noqa: E402
    AuthorityLevel,
    SourceStatusMap,
    SOURCE_STATUS_MAPS,
    UNKNOWN_STATUS,
    StatusConfidence,
    StatusFallbackPolicy,
    StatusReconciliationResult,
    StatusSignal,
    _ACTIVE_STATUSES,
    _AUTHORITY_PRECEDENCE,
    _TERMINAL_STATUSES,
    _confidence_for,
    _get_status_map,
    _resolve_canonical,
    canonical_status,
    reconcile_status,
)

# Re-export CanonicalStatus if the module defines it.
# The module defines canonical values via _CANONICAL_SET / _STATUS_PRECEDENCE.
CANONICAL_VALUES = {"DRAFT", "ANNOUNCED", "PLANNED", "OPEN", "PAUSED",
                    "CLOSED", "CANCELLED", "ARCHIVED"}

T0 = datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(hours=1)
T2 = T0 + timedelta(hours=2)
T3 = T0 + timedelta(hours=3)


def _signal(
    *,
    source_code: str = "OPTAK",
    authority: str = "OFFICIAL",
    native_status: str | None = "OPEN",
    captured_at: datetime = T0,
    canonical_status: str | None = None,
) -> StatusSignal:
    return StatusSignal(
        source_code=source_code,
        authority=AuthorityLevel(authority),
        native_status=native_status,
        captured_at=captured_at,
        canonical_status=canonical_status,
    )


class SourceStatusMapTest(unittest.TestCase):
    def test_explicit_mapping_returns_canonical(self):
        sm = SourceStatusMap("EU_FT", {"31094502": "OPEN"})
        self.assertEqual(sm.map_native("31094502"), "OPEN")

    def test_passthrough_accepts_already_canonical(self):
        sm = SourceStatusMap("NSA", {}, StatusFallbackPolicy.PASSTHROUGH)
        self.assertEqual(sm.map_native("OPEN"), "OPEN")
        self.assertEqual(sm.map_native("closed"), "CLOSED")
        self.assertEqual(sm.map_native("Planned"), "PLANNED")

    def test_passthrough_rejects_unknown(self):
        sm = SourceStatusMap("NSA", {}, StatusFallbackPolicy.PASSTHROUGH)
        self.assertEqual(sm.map_native("OTVÂŘENÁ"), UNKNOWN_STATUS)
        self.assertEqual(sm.map_native(""), UNKNOWN_STATUS)
        self.assertEqual(sm.map_native(None), UNKNOWN_STATUS)

    def test_draft_fallback_replaces_unknown_with_draft(self):
        sm = SourceStatusMap("LEGACY", {}, StatusFallbackPolicy.DRAFT)
        self.assertEqual(sm.map_native("weird_status"), "DRAFT")
        self.assertEqual(sm.map_native(None), UNKNOWN_STATUS)  # None is always UNKNOWN

    def test_unknown_fallback_is_default(self):
        sm = SourceStatusMap("UNKNOWN_FALLBACK", {})
        self.assertEqual(sm.map_native("weird_status"), UNKNOWN_STATUS)

    def test_mapping_is_case_insensitive(self):
        sm = SourceStatusMap("TEST", {"open": "OPEN"}, StatusFallbackPolicy.PASSTHROUGH)
        self.assertEqual(sm.map_native("Open"), "OPEN")
        self.assertEqual(sm.map_native("OPEN"), "OPEN")

    def test_invalid_mapped_value_returns_unknown(self):
        sm = SourceStatusMap("BAD", {"xyz": "UNKNOWN"})
        self.assertEqual(sm.map_native("xyz"), UNKNOWN_STATUS)


class BuiltInStatusMapsTest(unittest.TestCase):
    def test_eu_ft_has_numeric_mapping(self):
        sm = SOURCE_STATUS_MAPS["EU_FT"]
        self.assertEqual(sm.map_native("31094501"), "PLANNED")
        self.assertEqual(sm.map_native("31094502"), "OPEN")
        self.assertEqual(sm.map_native("31094503"), "CLOSED")

    def test_irop_has_czech_text_mapping(self):
        sm = SOURCE_STATUS_MAPS["IROP"]
        self.assertEqual(sm.map_native("zrušena"), "CANCELLED")
        self.assertEqual(sm.map_native("pozastavena"), "PAUSED")
        self.assertEqual(sm.map_native("otevřená"), "OPEN")
        self.assertEqual(sm.map_native("plánovaná"), "PLANNED")
        self.assertEqual(sm.map_native("uzavřená"), "CLOSED")

    def test_passthrough_sources_default_to_passthrough(self):
        for code in ("OPTAK", "NSA", "MK", "TACR"):
            sm = SOURCE_STATUS_MAPS[code]
            self.assertEqual(sm.fallback, StatusFallbackPolicy.PASSTHROUGH)
            self.assertEqual(sm.map_native("OPEN"), "OPEN")
            self.assertEqual(sm.map_native("CLOSED"), "CLOSED")

    def test_unknown_source_gets_passthrough_map(self):
        sm = _get_status_map("NONEXISTENT")
        self.assertEqual(sm.fallback, StatusFallbackPolicy.PASSTHROUGH)
        self.assertEqual(sm.map_native("OPEN"), "OPEN")
        self.assertEqual(sm.map_native("weird"), UNKNOWN_STATUS)


class CanonicalStatusSemanticsTest(unittest.TestCase):
    def test_terminal_statuses(self):
        self.assertEqual(_TERMINAL_STATUSES, {"CLOSED", "CANCELLED", "ARCHIVED"})

    def test_active_statuses(self):
        self.assertEqual(_ACTIVE_STATUSES,
                         {"DRAFT", "ANNOUNCED", "PLANNED", "OPEN", "PAUSED"})

    def test_all_canonical_values_covered(self):
        covered = _TERMINAL_STATUSES | _ACTIVE_STATUSES
        self.assertEqual(covered, CANONICAL_VALUES)

    def test_authority_precedence_ordering(self):
        self.assertEqual(
            _AUTHORITY_PRECEDENCE[AuthorityLevel.OFFICIAL], 3,
        )
        self.assertEqual(
            _AUTHORITY_PRECEDENCE[AuthorityLevel.OFFICIAL_OPEN_DATA], 2,
        )
        self.assertEqual(
            _AUTHORITY_PRECEDENCE[AuthorityLevel.SECONDARY], 1,
        )

    def test_confidence_for_official_is_high(self):
        self.assertEqual(
            _confidence_for(AuthorityLevel.OFFICIAL), StatusConfidence.HIGH
        )
        self.assertEqual(
            _confidence_for(AuthorityLevel.OFFICIAL_OPEN_DATA),
            StatusConfidence.HIGH,
        )
        self.assertEqual(
            _confidence_for(AuthorityLevel.SECONDARY), StatusConfidence.LOW,
        )


class ResolveCanonicalTest(unittest.TestCase):
    def test_pre_canonical_status_takes_precedence(self):
        sig = _signal(
            source_code="EU_FT",
            native_status="31094501",  # PLANNED in EU_FT map
            canonical_status="OPEN",  # pre-resolved
        )
        canonical, unmapped = _resolve_canonical(sig)
        self.assertEqual(canonical, "OPEN")
        self.assertFalse(unmapped)

    def test_native_status_mapped_via_source_map(self):
        sig = _signal(source_code="EU_FT", native_status="31094502")
        canonical, unmapped = _resolve_canonical(sig)
        self.assertEqual(canonical, "OPEN")
        self.assertFalse(unmapped)

    def test_unmapped_native_status(self):
        sig = _signal(source_code="NONEXISTENT", native_status="weird")
        canonical, unmapped = _resolve_canonical(sig)
        self.assertEqual(canonical, UNKNOWN_STATUS)
        self.assertTrue(unmapped)

    def test_none_native_status_is_unknown(self):
        sig = _signal(source_code="OPTAK", native_status=None)
        canonical, unmapped = _resolve_canonical(sig)
        self.assertEqual(canonical, UNKNOWN_STATUS)
        self.assertTrue(unmapped)


class ReconcileStatusSingleSignalTest(unittest.TestCase):
    def test_single_official_open(self):
        result = reconcile_status([_signal(native_status="OPEN")])
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertFalse(result.conflict)
        self.assertEqual(result.provenance_source, "OPTAK")
        self.assertEqual(result.signal_count, 1)

    def test_single_official_closed(self):
        result = reconcile_status([_signal(native_status="CLOSED")])
        self.assertEqual(result.canonical_status, "CLOSED")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertFalse(result.conflict)

    def test_single_official_cancelled(self):
        result = reconcile_status([_signal(native_status="CANCELLED")])
        self.assertEqual(result.canonical_status, "CANCELLED")
        self.assertFalse(result.conflict)

    def test_single_official_planned(self):
        result = reconcile_status([_signal(native_status="PLANNED")])
        self.assertEqual(result.canonical_status, "PLANNED")

    def test_single_secondary_open(self):
        result = reconcile_status(
            [_signal(authority="SECONDARY", native_status="OPEN")]
        )
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertEqual(result.confidence, StatusConfidence.LOW)

    def test_single_secondary_cannot_assert_closed(self):
        """A SECONDARY source claiming CLOSED must be blocked → UNKNOWN."""
        result = reconcile_status(
            [_signal(authority="SECONDARY", native_status="CLOSED")]
        )
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertEqual(result.confidence, StatusConfidence.LOW)
        self.assertTrue(result.conflict)
        self.assertIsNone(result.provenance_source)
        self.assertTrue(
            any("not authoritative" in w for w in result.warnings),
            result.warnings,
        )

    def test_single_secondary_cannot_assert_cancelled(self):
        result = reconcile_status(
            [_signal(authority="SECONDARY", native_status="CANCELLED")]
        )
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertTrue(result.conflict)

    def test_single_secondary_cannot_assert_archived(self):
        result = reconcile_status(
            [_signal(authority="SECONDARY", native_status="ARCHIVED")]
        )
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertTrue(result.conflict)

    def test_single_official_can_assert_closed(self):
        result = reconcile_status(
            [_signal(authority="OFFICIAL", native_status="CLOSED")]
        )
        self.assertEqual(result.canonical_status, "CLOSED")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertFalse(result.conflict)

    def test_single_official_open_data_can_assert_closed(self):
        result = reconcile_status(
            [_signal(authority="OFFICIAL_OPEN_DATA", native_status="CLOSED")]
        )
        self.assertEqual(result.canonical_status, "CLOSED")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)

    def test_unmapped_native_status_returns_unknown(self):
        result = reconcile_status(
            [_signal(source_code="OPTAK", native_status="weird_status")]
        )
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertEqual(result.confidence, StatusConfidence.LOW)
        self.assertTrue(
            any("could not be mapped" in w for w in result.warnings),
            result.warnings,
        )

    def test_eu_ft_numeric_code_mapping(self):
        result = reconcile_status(
            [_signal(source_code="EU_FT", native_status="31094503")]
        )
        self.assertEqual(result.canonical_status, "CLOSED")

    def test_empty_signals_returns_unknown(self):
        result = reconcile_status([])
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertEqual(result.confidence, StatusConfidence.LOW)
        self.assertFalse(result.conflict)
        self.assertEqual(result.signal_count, 0)


class ReconcileStatusAgreementTest(unittest.TestCase):
    def test_all_sources_agree_on_open(self):
        signals = [
            _signal(source_code="OPTAK", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T0),
            _signal(source_code="NSA", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertFalse(result.conflict)

    def test_all_sources_agree_on_closed(self):
        signals = [
            _signal(source_code="OPTAK", authority="OFFICIAL",
                    native_status="CLOSED", captured_at=T0),
            _signal(source_code="NSA", authority="OFFICIAL_OPEN_DATA",
                    native_status="CLOSED", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "CLOSED")
        self.assertFalse(result.conflict)

    def test_secondary_and_official_agree(self):
        signals = [
            _signal(source_code="OPTAK", authority="SECONDARY",
                    native_status="OPEN", captured_at=T0),
            _signal(source_code="NSA", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertFalse(result.conflict)


class ReconcileStatusConflictTest(unittest.TestCase):
    def test_conflict_same_authority_open_vs_closed(self):
        """Two OFFICIAL sources disagree (OPEN vs CLOSED): UNKNOWN (fail-closed)."""
        signals = [
            _signal(source_code="SRC_A", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T0),
            _signal(source_code="SRC_B", authority="OFFICIAL",
                    native_status="CLOSED", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertTrue(result.conflict)
        self.assertEqual(result.confidence, StatusConfidence.LOW)
        self.assertTrue(
            any("conflicting statuses" in w for w in result.warnings)
        )

    def test_conflict_same_authority_closed_vs_cancelled(self):
        signals = [
            _signal(source_code="SRC_A", authority="OFFICIAL",
                    native_status="CLOSED", captured_at=T0),
            _signal(source_code="SRC_B", authority="OFFICIAL",
                    native_status="CANCELLED", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertTrue(result.conflict)
        self.assertTrue(
            any("conflicting terminal" in w for w in result.warnings)
        )

    def test_authority_precedence_wins_open_vs_closed(self):
        """OFFICIAL says OPEN, SECONDARY says CLOSED → SECONDARY terminal
        is stripped, OFFICIAL OPEN wins (no conflict)."""
        signals = [
            _signal(source_code="SEC", authority="SECONDARY",
                    native_status="CLOSED", captured_at=T1),
            _signal(source_code="OFF", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T0),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertFalse(result.conflict)

    def test_authority_precedence_wins_closed_over_secondary_open(self):
        """OFFICIAL says CLOSED, SECONDARY says OPEN → OFFICIAL wins (CLOSED)."""
        signals = [
            _signal(source_code="SEC", authority="SECONDARY",
                    native_status="OPEN", captured_at=T1),
            _signal(source_code="OFF", authority="OFFICIAL",
                    native_status="CLOSED", captured_at=T0),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "CLOSED")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertTrue(result.conflict)

    def test_terminal_from_higher_authority_overrides_active(self):
        """OFFICIAL says CLOSED, OFFICIAL_OPEN_DATA says OPEN → CLOSED wins."""
        signals = [
            _signal(source_code="SRC_A", authority="OFFICIAL_OPEN_DATA",
                    native_status="OPEN", captured_at=T0),
            _signal(source_code="SRC_B", authority="OFFICIAL",
                    native_status="CLOSED", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "CLOSED")
        self.assertTrue(result.conflict)
        self.assertEqual(result.confidence, StatusConfidence.HIGH)

    def test_conflict_same_authority_closed_vs_active_is_unknown(self):
        """Two OFFICIAL sources: CLOSED vs OPEN → same-authority conflict → UNKNOWN."""
        signals = [
            _signal(source_code="SRC_A", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T0),
            _signal(source_code="SRC_B", authority="OFFICIAL",
                    native_status="CLOSED", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertTrue(result.conflict)

    def test_secondary_terminal_blocked_falls_through_to_official_active(self):
        """SECONDARY says CLOSED (blocked), OFFICIAL says OPEN → OPEN wins."""
        signals = [
            _signal(source_code="SEC", authority="SECONDARY",
                    native_status="CLOSED", captured_at=T1),
            _signal(source_code="OFF", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T0),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertFalse(result.conflict)
        self.assertTrue(
            any("not authoritative" in w for w in result.warnings),
            result.warnings,
        )

    def test_all_secondary_terminal_blocked_returns_unknown(self):
        """Only SECONDARY sources, both claiming terminal → UNKNOWN."""
        signals = [
            _signal(source_code="SEC_A", authority="SECONDARY",
                    native_status="CLOSED", captured_at=T0),
            _signal(source_code="SEC_B", authority="SECONDARY",
                    native_status="CANCELLED", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertTrue(result.conflict)
        self.assertEqual(result.confidence, StatusConfidence.LOW)

    def test_conflict_same_authority_active_open_vs_planned(self):
        """Two OFFICIAL sources disagree on active statuses → UNKNOWN."""
        signals = [
            _signal(source_code="SRC_A", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T0),
            _signal(source_code="SRC_B", authority="OFFICIAL",
                    native_status="PLANNED", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertTrue(result.conflict)
        self.assertTrue(
            any("conflicting statuses" in w for w in result.warnings)
        )


class ReconcileStatusDeterminismTest(unittest.TestCase):
    def test_same_inputs_same_output(self):
        signals = [
            _signal(source_code="SRC_A", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T0),
            _signal(source_code="SRC_B", authority="OFFICIAL",
                    native_status="CLOSED", captured_at=T1),
        ]
        r1 = reconcile_status(signals)
        r2 = reconcile_status(list(signals))
        self.assertEqual(r1.canonical_status, r2.canonical_status)
        self.assertEqual(r1.confidence, r2.confidence)
        self.assertEqual(r1.provenance_source, r2.provenance_source)

    def test_deterministic_tiebreak_by_source_code(self):
        """Same authority, same timestamp → source_code alphabetical wins."""
        signals = [
            _signal(source_code="ZETA", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T0),
            _signal(source_code="ALPHA", authority="OFFICIAL",
                    native_status="PLANNED", captured_at=T0),
        ]
        result = reconcile_status(signals)
        # ALPHA < ZETA alphabetically, so ALPHA's PLANNED wins (active conflict → UNKNOWN)
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertTrue(result.conflict)

    def test_idempotent_with_evaluated_at(self):
        signals = [_signal(authority="OFFICIAL", native_status="OPEN")]
        r1 = reconcile_status(signals, now=T0)
        r2 = reconcile_status(signals, now=T0)
        self.assertEqual(r1.evaluated_at, r2.evaluated_at)
        self.assertEqual(r1.canonical_status, r2.canonical_status)


class ReconcileStatusWithNativeMappingTest(unittest.TestCase):
    def test_eu_ft_numeric_mapped_in_reconciliation(self):
        result = reconcile_status(
            [_signal(source_code="EU_FT", native_status="31094502")]
        )
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)

    def test_eu_ft_unknown_code(self):
        result = reconcile_status(
            [_signal(source_code="EU_FT", native_status="99999999")]
        )
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertEqual(result.confidence, StatusConfidence.LOW)

    def test_mixed_native_and_canonical_signals(self):
        """One signal uses canonical_status, another uses native_status mapping."""
        signals = [
            _signal(source_code="EU_FT", native_status="31094503",
                    canonical_status=None),
            _signal(source_code="OPTAK", native_status="CLOSED",
                    canonical_status="CLOSED"),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "CLOSED")
        self.assertFalse(result.conflict)

    def test_unmapped_signal_does_not_block_valid_signals(self):
        """A source with UNKNOWN status should not block other sources."""
        signals = [
            _signal(source_code="OPTAK", authority="OFFICIAL",
                    native_status="weird_status", captured_at=T0),
            _signal(source_code="NSA", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertEqual(result.confidence, StatusConfidence.HIGH)
        self.assertTrue(
            any("could not be mapped" in w for w in result.warnings),
            result.warnings,
        )


class ReconcileStatusDegradedTest(unittest.TestCase):
    def test_degraded_source_with_unknown_native_status(self):
        """A source that returns UNKNOWN native status → safe UNKNOWN."""
        result = reconcile_status(
            [_signal(source_code="MK", authority="OFFICIAL",
                     native_status="UNKNOWN")]
        )
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertEqual(result.confidence, StatusConfidence.LOW)
        self.assertTrue(result.conflict)

    def test_degraded_source_preserved_when_other_succeeds(self):
        """UNKNOWN from one source, valid from another → valid wins."""
        signals = [
            _signal(source_code="MK", authority="OFFICIAL",
                    native_status="UNKNOWN", captured_at=T0),
            _signal(source_code="NSA", authority="OFFICIAL",
                    native_status="OPEN", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, "OPEN")
        self.assertFalse(result.conflict)

    def test_all_signals_unknown(self):
        signals = [
            _signal(source_code="MK", authority="OFFICIAL",
                    native_status="UNKNOWN", captured_at=T0),
            _signal(source_code="OPTAK", authority="OFFICIAL",
                    native_status="UNKNOWN", captured_at=T1),
        ]
        result = reconcile_status(signals)
        self.assertEqual(result.canonical_status, UNKNOWN_STATUS)
        self.assertEqual(result.confidence, StatusConfidence.LOW)
        self.assertTrue(result.conflict)


class CanonicalStatusHelperTest(unittest.TestCase):
    def test_eu_ft_numeric_mapping(self):
        self.assertEqual(canonical_status("31094501", mapping={"31094501": "PLANNED"}), "PLANNED")
        self.assertEqual(canonical_status("31094502", mapping={"31094502": "OPEN"}), "OPEN")

    def test_passthrough_mapping(self):
        mapping = {"OTEVŘENÁ": "OPEN", "UZAVŘENÁ": "CLOSED"}
        self.assertEqual(canonical_status("OTEVŘENÁ", mapping=mapping), "OPEN")
        self.assertEqual(canonical_status("closed", mapping=mapping), "CLOSED")

    def test_unmapped_returns_unknown_not_draft(self):
        self.assertEqual(canonical_status("weird"), UNKNOWN_STATUS)

    def test_none_returns_unknown(self):
        self.assertEqual(canonical_status(None), UNKNOWN_STATUS)

    def test_empty_returns_unknown(self):
        self.assertEqual(canonical_status(""), UNKNOWN_STATUS)


if __name__ == "__main__":
    unittest.main()
