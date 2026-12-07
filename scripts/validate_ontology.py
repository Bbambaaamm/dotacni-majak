from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY = ROOT / "data" / "ontology" / "v1"

KNOWN_RELATIONS = frozenset({"BROADER", "NARROWER", "RELATED", "PART_OF"})
_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


class OntologyValidationError(ValueError):
    """Raised when the ontology data violates governance invariants.

    A governance error is an *explicit* UNKNOWN/error state: it is never
    silently swallowed as a success. Validation is local, deterministic and
    has no external/network/LLM dependency (zero-cost, fail-closed).
    """


def load(name: str, root: str | Path | None = None) -> dict:
    directory = Path(root) if root else ONTOLOGY
    return json.loads((directory / name).read_text(encoding="utf-8"))


def _read_version(root: Path) -> str:
    path = root / "VERSION"
    if not path.exists():
        raise OntologyValidationError(
            f"Missing authoritative version file: {path.name}"
        )
    content = path.read_text(encoding="utf-8").strip()
    if not _VERSION_RE.match(content):
        raise OntologyValidationError(
            f"VERSION must be a semver MAJOR.MINOR.PATCH token, got: {content!r}"
        )
    return content


def _check_version_consistency(root: Path, version: str, payloads: list[dict]) -> None:
    for payload in payloads:
        embedded = payload.get("version")
        if embedded is None:
            raise OntologyValidationError(
                f"ontology payload missing 'version' field: {payload.get('$id', '?')}"
            )
        if embedded != version:
            raise OntologyValidationError(
                f"version mismatch: VERSION={version!r} but payload version={embedded!r}"
            )


def validate(directory: str | Path | None = None) -> dict:
    """Validate the ontology under ``directory`` (defaults to ONTOLOGY).

    Raises :class:`OntologyValidationError` (explicit error state) on any
    invariant violation. Returns a summary dict on success.
    """
    root = Path(directory) if directory else ONTOLOGY

    terms = load("terms.json", root)
    edges = load("edges.json", root)
    synonyms = load("synonyms.json", root)

    version = _read_version(root)
    _check_version_consistency(root, version, [terms, edges, synonyms])

    term_list = terms["terms"]
    codes = [str(t["code"]) for t in term_list]
    if len(codes) != len(set(codes)):
        raise OntologyValidationError("Duplicate ontology term code")
    code_set = set(codes)

    for edge in edges["edges"]:
        source = str(edge["from"])
        target = str(edge["to"])
        if source not in code_set or target not in code_set:
            raise OntologyValidationError(f"Unknown edge term: {edge}")
        relation = str(edge["relation"])
        if relation not in KNOWN_RELATIONS:
            raise OntologyValidationError(f"Unknown relation: {edge}")
        if not 0 < float(edge["weight"]) <= 1:
            raise OntologyValidationError(f"Invalid edge weight: {edge}")

    seen_synonyms: set[tuple[str, str, str]] = set()
    for synonym in synonyms["synonyms"]:
        if str(synonym["term"]) not in code_set:
            raise OntologyValidationError(f"Unknown synonym term: {synonym}")
        if not 0 < float(synonym["weight"]) <= 1:
            raise OntologyValidationError(f"Invalid synonym weight: {synonym}")
        key = (
            str(synonym["term"]),
            str(synonym["language"]),
            str(synonym["text"]).casefold(),
        )
        if key in seen_synonyms:
            raise OntologyValidationError(f"Duplicate synonym: {synonym}")
        seen_synonyms.add(key)

    broader: dict[str, list[str]] = defaultdict(list)
    for edge in edges["edges"]:
        if str(edge["relation"]) == "BROADER":
            broader[str(edge["from"])].append(str(edge["to"]))

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise OntologyValidationError(f"BROADER cycle detected at {node}")
        if node in visited:
            return
        visiting.add(node)
        for parent in broader[node]:
            visit(parent)
        visiting.discard(node)
        visited.add(node)

    for code in codes:
        visit(code)

    return {
        "version": version,
        "terms": len(codes),
        "edges": len(edges["edges"]),
        "synonyms": len(synonyms["synonyms"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = __import__("argparse").ArgumentParser(
        description="Validate the Dotační maják ontology data (version, "
        "duplicates, cycles, integrity)."
    )
    parser.add_argument("--directory", default=str(ONTOLOGY),
                        help="ontology directory to validate")
    args = parser.parse_args(argv)
    try:
        summary = validate(args.directory)
    except OntologyValidationError as exc:
        print(f"FAIL ontology v? validation: {exc}", file=sys.stderr)
        return 1
    print(
        f"OK ontology v{summary['version']}: "
        f"{summary['terms']} terms, "
        f"{summary['edges']} edges, {summary['synonyms']} synonyms"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
