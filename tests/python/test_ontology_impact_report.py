from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "search" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import ontology_impact_report as report_mod  # noqa: E402
from dotacni_majak_search.golden import (  # noqa: E402
    GoldenCandidate,
    GoldenQuery,
    RelevanceJudgment,
    load_golden_dataset,
)
from dotacni_majak_search.ontology import OntologyIndex  # noqa: E402

ONTOLOGY_DIR = ROOT / "data" / "ontology" / "v1"
GOLDEN_PATH = ROOT / "data" / "golden" / "search-v1.json"


def _index(term_names, synonyms, edges):
    return OntologyIndex(term_names=term_names, synonyms=synonyms, edges=edges)


class ImpactReportUnitTests(unittest.TestCase):
    def test_real_dataset_all_pass(self):
        ontology = OntologyIndex.from_directory(ONTOLOGY_DIR)
        queries = load_golden_dataset(GOLDEN_PATH)
        report = report_mod.compute_impact(
            ontology, queries, report_mod.load_ontology_version(ONTOLOGY_DIR)
        )
        self.assertTrue(report.ok, report_mod.format_summary(report))
        self.assertEqual(report.passed_queries, report.total_queries)
        for q in report.queries:
            self.assertTrue(q.passed, q.query_id)

    def test_missing_expected_term_is_flagged(self):
        ontology = _index({"TENNIS": "tenis"}, [], [])
        query = GoldenQuery(
            query_id="missing",
            text="tenis",
            expected_terms=("TENNIS", "SPORT"),
            candidates=(
                GoldenCandidate("rel", RelevanceJudgment.RELEVANT, ("TENNIS",)),
                GoldenCandidate("irr", RelevanceJudgment.IRRELEVANT, ("SPORT",)),
            ),
        )
        report = report_mod.compute_impact(ontology, (query,), "1.0.0")
        self.assertFalse(report.ok)
        self.assertFalse(report.queries[0].expected_terms_met)

    def test_ranking_flip_is_flagged_as_regression(self):
        ontology = _index(
            {"TENNIS": "tenis", "SPORT": "sport"},
            [],
            [{"from": "TENNIS", "to": "SPORT", "relation": "BROADER", "weight": 1}],
        )
        query = GoldenQuery(
            query_id="flip",
            text="tenis",
            expected_terms=("TENNIS", "SPORT"),
            candidates=(
                GoldenCandidate("rel", RelevanceJudgment.RELEVANT, ("TENNIS",)),
                GoldenCandidate(
                    "irr", RelevanceJudgment.IRRELEVANT, ("TENNIS", "SPORT")
                ),
            ),
        )
        report = report_mod.compute_impact(ontology, (query,), "1.0.0")
        self.assertFalse(report.ok)
        self.assertTrue(report.queries[0].expected_terms_met)
        self.assertFalse(report.queries[0].relevance_ordering_ok)

    def test_correct_ordering_passes(self):
        ontology = _index(
            {"TENNIS": "tenis", "SPORT": "sport"},
            [],
            [{"from": "TENNIS", "to": "SPORT", "relation": "BROADER", "weight": 1}],
        )
        query = GoldenQuery(
            query_id="ok",
            text="tenis",
            expected_terms=("TENNIS", "SPORT"),
            candidates=(
                GoldenCandidate(
                    "rel", RelevanceJudgment.RELEVANT, ("TENNIS", "SPORT")
                ),
                GoldenCandidate("irr", RelevanceJudgment.IRRELEVANT, ("TENNIS",)),
            ),
        )
        report = report_mod.compute_impact(ontology, (query,), "1.0.0")
        self.assertTrue(report.ok)
        self.assertTrue(report.queries[0].passed)

    def test_empty_dataset_is_not_ok(self):
        report = report_mod.compute_impact(_index({}, [], []), (), "1.0.0")
        self.assertFalse(report.ok)
        self.assertEqual(report.total_queries, 0)

    def test_version_read_from_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "VERSION").write_text("1.0.0\n", encoding="utf-8")
            self.assertEqual(report_mod.load_ontology_version(tmp), "1.0.0")

    def test_version_falls_back_to_terms_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "terms.json").write_text(
                json.dumps({"version": "1.0.0", "terms": []}),
                encoding="utf-8",
            )
            self.assertEqual(report_mod.load_ontology_version(tmp), "1.0.0")

    def test_main_exits_nonzero_on_regression(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "VERSION").write_text("1.0.0\n", encoding="utf-8")
            (tmp / "terms.json").write_text(
                json.dumps({
                    "version": "1.0.0",
                    "terms": [
                        {"code": "TENNIS", "name": "tenis", "domain": "SPORT", "active": True},
                        {"code": "SPORT", "name": "sport", "domain": "SPORT", "active": True},
                    ],
                }),
                encoding="utf-8",
            )
            (tmp / "synonyms.json").write_text(
                json.dumps({"version": "1.0.0", "synonyms": []}),
                encoding="utf-8",
            )
            (tmp / "edges.json").write_text(
                json.dumps({"version": "1.0.0", "edges": [
                    {"from": "TENNIS", "to": "SPORT", "relation": "BROADER", "weight": 1}
                ]}),
                encoding="utf-8",
            )
            golden = tmp / "golden.json"
            golden.write_text(json.dumps({
                "version": "1.0.0",
                "queries": [
                    {
                        "id": "flip",
                        "query": "tenis",
                        "expected_terms": ["TENNIS"],
                        "candidates": [
                            {"id": "rel", "label": "relevant",
                             "ontology_terms": ["TENNIS"]},
                            {"id": "irr", "label": "irrelevant",
                             "ontology_terms": ["TENNIS", "SPORT"]},
                        ],
                    }
                ],
            }), encoding="utf-8")
            rc = report_mod.main(["--ontology", str(tmp), "--golden", str(golden)])
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
