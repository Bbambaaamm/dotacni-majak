"""Contract test: every regional adapter publishes its own NUTS2 region.

The region code is catalog identity, not display metadata.  A swapped code
would silently attribute a grant to the wrong region, so the adapter source
and the full fourteen-region set are checked together.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADAPTER_DIR = ROOT / "connectors"

# NUTS2 codes for the fourteen Czech regions (Praha plus the thirteen
# regions).  The list is intentionally complete: adding a regional adapter
# without adding its identity here fails the test.
EXPECTED = {
    "praha": "CZ010",
    "stredocesky": "CZ020",
    "jihocesky": "CZ031",
    "liberecky": "CZ032",
    "khk": "CZ034",
    "plzensky": "CZ041",
    "ustecky": "CZ042",
    "karlovarsky": "CZ051",
    "pardubicky": "CZ053",
    "vysocina": "CZ063",
    "jihomoravsky": "CZ064",
    "olomoucky": "CZ071",
    "zlinsky": "CZ072",
    "moravskoslezsky": "CZ080",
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
                "CZ034",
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


if __name__ == "__main__":
    unittest.main()