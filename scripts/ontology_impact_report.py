"""Deterministic ontology impact report against the golden dataset.

This is a governance/regression gate for issue #267 (ontology governance):
when the ontology changes, run this script to see whether the golden search
dataset still behaves as expected. It is *not* an LLM/NLP operation — it is a
pure function of the versioned ontology data and the golden dataset.

For every golden query it reports:
  - the set of expected ontology terms that were NOT resolved (UNKNOWN state),
  - the overlap score of each candidate,
  - whether the expected relevance ordering holds
    (relevant candidate scores strictly higher than irrelevant).

Exit code 0 means every query passed; 1 means a regression was detected
(fail-closed). No external/network/LLM dependency (zero-cost).
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "search" / "src"))

from dotacni_majak_search.golden import (  # noqa: E402
    GoldenCandidate,
    GoldenQuery,
    RelevanceJudgment,
    load_golden_dataset,
)
from dotacni_majak_search.ontology import OntologyIndex  # noqa: E402

ONTOLOGY_DIR = ROOT / "data" / "ontology" / "v1"
GOLDEN_PATH = ROOT / "data" / "golden" / "search-v1.json"


@dataclass(slots=True)
class CandidateImpact:
    candidate_id: str
    label: str
    score: float
    is_relevant: bool


@dataclass(slots=True)
class QueryImpact:
    query_id: str
    text: str
    resolved_terms: list[str]
    expected_terms_met: bool
    relevance_ordering_ok: bool
    passed: bool
    candidates: list[CandidateImpact] = field(default_factory=list)


@dataclass(slots=True)
class ImpactReport:
    ontology_version: str
    total_queries: int
    passed_queries: int
    failed_queries: int
    queries: list[QueryImpact]
    ok: bool


def load_ontology_version(directory: str | Path) -> str:
    path = Path(directory) / "VERSION"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    terms = json.loads((Path(directory) / "terms.json").read_text(encoding="utf-8"))
    return str(terms.get("version", "unknown"))


def _max(scores: list[float]) -> float | None:
    return max(scores) if scores else None


def compute_impact(
    ontology: OntologyIndex,
    queries: tuple[GoldenQuery, ...],
    ontology_version: str = "unknown",
) -> ImpactReport:
    query_impacts: list[QueryImpact] = []
    passed = 0

    for query in queries:
        resolved = ontology.resolve(query.text)
        resolved_terms = sorted(resolved)
        resolved_set = set(resolved_terms)

        expected_terms_met = set(query.expected_terms).issubset(resolved_set)

        scores_by_label: dict[RelevanceJudgment, list[float]] = {}
        candidate_impacts: list[CandidateImpact] = []
        for candidate in sorted(query.candidates, key=lambda c: c.candidate_id):
            score = ontology.score_terms(resolved, candidate.ontology_terms)
            is_relevant = candidate.label == RelevanceJudgment.RELEVANT
            candidate_impacts.append(
                CandidateImpact(
                    candidate_id=candidate.candidate_id,
                    label=candidate.label.value,
                    score=score,
                    is_relevant=is_relevant,
                )
            )
            scores_by_label.setdefault(candidate.label, []).append(score)

        max_relevant = _max(scores_by_label.get(RelevanceJudgment.RELEVANT, []))
        max_irrelevant = _max(scores_by_label.get(RelevanceJudgment.IRRELEVANT, []))
        # Fail-closed: ordering can only be confirmed when both sides exist.
        relevance_ordering_ok = (
            max_relevant is not None
            and max_irrelevant is not None
            and max_relevant > max_irrelevant
        )

        passed_query = expected_terms_met and relevance_ordering_ok
        if passed_query:
            passed += 1

        query_impacts.append(
            QueryImpact(
                query_id=query.query_id,
                text=query.text,
                resolved_terms=resolved_terms,
                expected_terms_met=expected_terms_met,
                relevance_ordering_ok=relevance_ordering_ok,
                passed=passed_query,
                candidates=candidate_impacts,
            )
        )

    total = len(queries)
    return ImpactReport(
        ontology_version=ontology_version,
        total_queries=total,
        passed_queries=passed,
        failed_queries=total - passed,
        queries=query_impacts,
        ok=(passed == total and total > 0),
    )


def format_summary(report: ImpactReport) -> str:
    lines = [
        f"ontology v{report.ontology_version}: "
        f"{report.passed_queries}/{report.total_queries} golden queries passed",
    ]
    for q in report.queries:
        if not q.passed:
            lines.append(
                f"  FAIL {q.query_id}: "
                f"expected_terms_met={q.expected_terms_met} "
                f"relevance_ordering_ok={q.relevance_ordering_ok}"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report ontology impact on the golden dataset (regression gate)."
    )
    parser.add_argument("--ontology", default=str(ONTOLOGY_DIR))
    parser.add_argument("--golden", default=str(GOLDEN_PATH))
    parser.add_argument(
        "--output",
        default=None,
        help="write full JSON report to this path (default: stdout)",
    )
    args = parser.parse_args(argv)

    ontology = OntologyIndex.from_directory(args.ontology)
    queries = load_golden_dataset(args.golden)
    report = compute_impact(
        ontology, queries, load_ontology_version(args.ontology)
    )

    if args.output:
        Path(args.output).write_text(
            json.dumps(asdict(report), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    print(format_summary(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
