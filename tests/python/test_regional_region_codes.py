"""Contract test: every regional adapter publishes its own NUTS3 kraj code.

The region code is catalog identity, not display metadata. A swapped code
would silently attribute a grant to the wrong region, so the adapter source,
the registry mapping, and the full fourteen-region set are checked together.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADAPTER_DIR = ROOT / "connectors"
sys.path.insert(0, str(ROOT / "packages" / "source-sdk" / "src"))
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))

from dotacni_majak_ingestion.regional_sources import REGIONAL_SOURCES

# NUTS3 kraj codes for the fourteen Czech regions (Praha plus the thirteen
# regions). The list is intentionally complete: adding a regional adapter
# without adding its identity here fails the test.
EXPECTED = {
    "praha": "CZ010",
    "stredocesky": "CZ020",
    "jihocesky": "CZ031",
    "liberecky": "CZ051",
    "khk": "CZ052",
    "plzensky": "CZ032",
    "ustecky": "CZ042",
    "karlovarsky": "CZ041",
    "pardubicky": "CZ053",
    "vysocina": "CZ063",
    "jihomoravsky": "CZ064",
    "olomoucky": "CZ071",
    "zlinsky": "CZ072",
    "moravskoslezsky": "CZ080",
}

# The thirteen generic registry entries. KHK stays on its dedicated
# normalizer and is covered by the adapter test above.
SOURCE_TO_DIRECTORY = {
    "PRAHA": "praha",
    "STC": "stredocesky",
    "JHC": "jihocesky",
    "LBK": "liberecky",
    "KVK": "karlovarsky",
    "PLK": "plzensky",
    "ULK": "ustecky",
    "PAK": "pardubicky",
    "VYS": "vysocina",
    "JMK": "jihomoravsky",
    "OLK": "olomoucky",
    "ZLK": "zlinsky",
    "MSK": "moravskoslezsky",
}

_REGION_CODE_RE = re.compile(r'"regionCode"\s*:\s*"(CZ\d{3})"')


class RegionalRegionCodeTest(unittest.TestCase):
    def test_each_adapter_declares_its_own_region(self) -> None:
        for directory, expected in sorted(EXPECTED.items()):
            adapter = next(
                (
                    path
                    for path in (ADAPTER_DIR / directory / "src").rglob("adapter.py")
                ),
                None,
            )
            self.assertIsNotNone(adapter, f"missing adapter for {directory}")
            assert adapter is not None
            text = adapter.read_text(encoding="utf-8")
            if directory == "stredocesky":
                # The guide is the official CZ020 source; keep the identity in
                # one explicit constant instead of a per-record metadata guess.
                self.assertIn('_REGION_CODE = "CZ020"', text)
                continue
            matches = _REGION_CODE_RE.findall(text)
            self.assertEqual(
                matches,
                [expected],
                f"{directory} must publish region {expected}, found {matches}",
            )

    def test_registry_mapping_matches_expected_region_and_adapter(self) -> None:
        self.assertEqual(set(SOURCE_TO_DIRECTORY), set(REGIONAL_SOURCES))
        for source_code, directory in sorted(SOURCE_TO_DIRECTORY.items()):
            expected = EXPECTED[directory]
            source = REGIONAL_SOURCES[source_code]
            self.assertEqual(source.mapping.region_code, expected, source_code)
            adapter = next(
                (
                    path
                    for path in (ADAPTER_DIR / directory / "src").rglob("adapter.py")
                ),
                None,
            )
            self.assertIsNotNone(adapter, f"missing adapter for {source_code}")
            assert adapter is not None
            text = adapter.read_text(encoding="utf-8")
            if directory == "stredocesky":
                self.assertIn('_REGION_CODE = "CZ020"', text)
            else:
                matches = _REGION_CODE_RE.findall(text)
                self.assertEqual(
                    matches,
                    [expected],
                    f"{source_code} must publish region {expected}, found {matches}",
                )

    def test_fourteen_regions_are_unique_and_complete(self) -> None:
        self.assertEqual(len(EXPECTED), 14)
        self.assertEqual(len(set(EXPECTED.values())), 14)
        self.assertEqual(
            set(EXPECTED.values()),
            {
                "CZ010",
                "CZ020",
                "CZ031",
                "CZ032",
                "CZ041",
                "CZ042",
                "CZ051",
                "CZ052",
                "CZ053",
                "CZ063",
                "CZ064",
                "CZ071",
                "CZ072",
                "CZ080",
            },
        )


if __name__ == "__main__":
    unittest.main()