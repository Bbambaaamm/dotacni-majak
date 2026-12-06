import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

from dotacni_majak_ingestion.regional_normalizer import RegionalNormalizer
from dotacni_majak_ingestion.regional_sources import REGIONAL_SOURCES, get_regional_source
from dotacni_majak_source_sdk import DiscoveryItem, NativeRecord

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
HASH = "a" * 64


def record_for(code: str, raw: dict, *, status: str | None = "OPEN", title: str = "Test výzva"):
    source = get_regional_source(code)
    return NativeRecord(
        source_code=source.code,
        external_id="TEST-1",
        detail_url="https://example.test/call/1",
        native_title=title,
        native_status=status,
        raw_fields=raw,
        snapshot_ids=[f"raw:{code.lower()}:{HASH}"],
    )


def normalize(code: str, raw: dict, **kwargs):
    source = get_regional_source(code)
    adapter = kwargs.pop("adapter", None)
    allowed = kwargs.pop("allowed_hosts", ())
    normalizer = RegionalNormalizer(
        mapping=source.mapping,
        allowed_hosts=allowed,
    )
    item = DiscoveryItem(
        external_id="TEST-1",
        detail_url="https://example.test/call/1",
        title_hint="Test výzva",
    )
    return normalizer.normalize(item, record_for(code, raw, **kwargs), NOW)


class RegionalNormalizerTest(unittest.TestCase):
    def test_registry_has_thirteen_generic_sources_and_khk_is_dedicated(self):
        self.assertEqual(len(REGIONAL_SOURCES), 13)
        self.assertNotIn("KHK", REGIONAL_SOURCES)
        self.assertEqual(
            {source.mapping.region_code for source in REGIONAL_SOURCES.values()},
            {
                "CZ010",
                "CZ020",
                "CZ031",
                "CZ032",
                "CZ041",
                "CZ042",
                "CZ051",
                "CZ053",
                "CZ063",
                "CZ064",
                "CZ071",
                "CZ072",
                "CZ080",
            },
        )

    def test_praha_publishes_limited_announcement_without_inventing_finance(self):
        grant = normalize(
            "PRAHA",
            {
                "programme": "Hlavní město Praha — dotační programy",
                "noticeNumber": "PMJ-2026-001",
                "submissionOpenAt": "2026-12-01T00:00:00+00:00",
                "submissionCloseAt": "2027-01-15T23:59:59+00:00",
                "coverageNote": "Oznámení z úřední desky; detail je v odkazu.",
            },
        )
        self.assertEqual(grant.source_code, "PRAHA")
        self.assertEqual(grant.status, "OPEN")
        self.assertEqual(grant.title, "Test výzva")
        self.assertIn("Oznámení z úřední desky", grant.summary)
        self.assertEqual(grant.submission_open_at, "2026-12-01T00:00:00+00:00")
        self.assertEqual(grant.submission_close_at, "2027-01-15T23:59:59+00:00")
        self.assertEqual(grant.eligible_costs, "")
        self.assertIsNone(grant.applicant_types_text)
        self.assertEqual(grant.verification_status, "PARTIALLY_VERIFIED")
        self.assertEqual(grant.content_hash, HASH)

    def test_stredocesky_uses_page_text_and_guide_link(self):
        grant = normalize(
            "STC",
            {
                "supportedActivitiesText": "Fond — rekonstrukce bytu\nLhůta: 1. 1. 2027 – 28. 2. 2027\nVýše dotace: do 500 000 Kč",
                "submissionWindowText": "1. 1. 2027 – 28. 2. 2027",
                "allocationText": "do 10 000 000 Kč",
                "applicantText": "fyzické osoby",
                "grantAmountText": "do 500 000 Kč",
                "cofinancingText": "min. 5 %",
                "sourceDocumentUrl": "https://stredoceskykraj.cz/documents/d/guide.pdf",
            },
            allowed_hosts=("stredoceskykraj.cz",),
        )
        self.assertIn("Fond — rekonstrukce bytu", grant.summary)
        # The official guide default must not become the programme title.
        self.assertEqual(grant.title, "Test výzva")
        self.assertEqual(grant.applicant_types_text, "fyzické osoby")
        self.assertIn("min. 5 %", grant.eligible_costs)
        self.assertTrue(
            any("Příručka středočeských fondů" in title and url.endswith("guide.pdf")
                for title, url in grant.document_links)
        )

    def test_liberecky_uses_allocation_and_fixed_region(self):
        grant = normalize(
            "LBK",
            {
                "category": "Krajské dotace",
                "summaryText": "Obnova sportoviště",
                "submissionOpenAt": "2026-02-24T23:00:00+00:00",
                "submissionCloseAt": "2026-11-30T22:59:59+00:00",
                "totalAllocationMinor": 6_000_000_000,
            },
        )
        self.assertIn("Obnova sportoviště", grant.summary)
        self.assertIn("60 000 000 Kč", grant.eligible_costs)
        self.assertEqual(grant.programme_name, "Krajské dotace")

    def test_karlovarsky_and_plzensky_region_codes_and_finance(self):
        kvk = normalize(
            "KVK",
            {
                "programme": "Program A",
                "area": "Obnova chodníku",
                "contactPerson": "Jan Novák",
            },
        )
        self.assertIn("Obnova chodníku", kvk.summary)
        self.assertIn("Jan Novák", kvk.summary)

        plk = normalize(
            "PLK",
            {
                "programme": "Program B",
                "department": "Školy",
                "supportedActivitiesText": "Vybavení do škol",
                "supportReasonText": "modernizace",
                "eligibleApplicantsText": "školy",
                "totalAllocationMinor": 1_274_510_500,
                "grantAmountMaxMinor": 150_000_000,
            },
        )
        self.assertIn("Vybavení do škol", plk.summary)
        self.assertEqual(plk.applicant_types_text, "školy")
        self.assertIn("12 745 105 Kč", plk.eligible_costs)
        self.assertIn("1 500 000 Kč", plk.eligible_costs)

    def test_pardubicky_and_jihomoravsky_finance(self):
        pak = normalize(
            "PAK",
            {
                "supportedActivitiesText": "Energetika",
                "eligibleApplicantsText": "SMČP",
                "grantAmountMinMinor": 1_000_000_000,
                "grantAmountMaxMinor": 20_000_000_000,
                "ownContributionMinBps": 4000,
                "ownContributionText": "min. 20 %",
            },
        )
        self.assertIn("10 000 000–200 000 000 Kč", pak.eligible_costs)
        self.assertIn("40 %", pak.eligible_costs)

        jmk = normalize(
            "JMK",
            {
                "programme": "Program JMK",
                "purposeText": "Turistika",
                "locationText": "Brno",
                "deadlineText": "10. 8. 2026",
                "totalAllocationMinor": 1_600_000_000,
                "grantAmountMinMinor": 1_000_000_000,
                "grantAmountMaxMinor": 20_000_000_000,
                "ownContributionMinBps": 4000,
                "ownContributionText": "min. 20 %",
                "eligibleApplicantsText": "obce",
            },
        )
        self.assertIn("Turistika", jmk.summary)
        self.assertIn("Brno", jmk.summary)
        self.assertIn("10 000 000–200 000 000 Kč", jmk.eligible_costs)
        self.assertEqual(jmk.applicant_types_text, "obce")

    def test_missing_data_stays_unknown(self):
        grant = normalize(
            "MSK",
            {
                "programme": "Program",
                "sourceCallCode": "MSK-1",
                "deadlineText": "31. 12. 2026",
            },
            status=None,
        )
        self.assertEqual(grant.status, "ANNOUNCED")
        self.assertEqual(grant.summary, "31. 12. 2026 · MSK-1")
        self.assertEqual(grant.eligible_costs, "")
        self.assertIsNone(grant.submission_open_at)
        self.assertIsNone(grant.submission_close_at)
        self.assertIsNone(grant.applicant_types_text)

    def test_identifiers_and_content_hash_are_stable(self):
        raw = {"supportedActivitiesText": "Test", "totalAllocationMinor": 100000}
        first = normalize("LBK", raw)
        second = normalize("LBK", raw)
        self.assertEqual(first.grant_call_id, second.grant_call_id)
        self.assertEqual(first.grant_version_id, second.grant_version_id)
        self.assertEqual(first.content_hash, HASH)
        self.assertTrue(first.canonical_slug.startswith("lbk-test-1"))

    def test_source_identity_mismatch_is_rejected(self):
        source = get_regional_source("LBK")
        normalizer = RegionalNormalizer(mapping=source.mapping)
        wrong = NativeRecord(
            source_code="JHC",
            external_id="TEST-1",
            detail_url="https://example.test/call/1",
            native_title="Test",
            raw_fields={},
            snapshot_ids=[f"raw:jhc:{HASH}"],
        )
        item = DiscoveryItem(
            external_id="TEST-1",
            detail_url="https://example.test/call/1",
        )
        with self.assertRaises(ValueError):
            normalizer.normalize(item, wrong, NOW)


if __name__ == "__main__":
    unittest.main()