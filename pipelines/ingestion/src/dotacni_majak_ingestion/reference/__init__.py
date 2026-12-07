"""Canonical reference (enum) registry for Dotační maják.

Single source of truth for the stable value sets used across the canonical
model that are otherwise expressed as inline ``CHECK`` constraints in the D1
migrations. Part of issue #227 ("M1 · Reference seed data a enum registry"):
manage reference data versionably and reproducibly.

Design constraints
------------------
- **Dependency-free (stdlib only).** This module MUST NOT import anything from
  the rest of the ingestion package so it can be loaded in isolation (the
  ingestion package ``__init__`` pulls in optional document-processing
  dependencies). Ingestion / normalisation code imports the constants
  directly: ``from dotacni_majak_ingestion.reference import ...``.
- **No canonical contract change.** The seeded ``applicant_types`` rows live in
  the versioned migration ``0028_seed_reference_data.sql`` (the awaited seed
  data, applied by the standard migration runner). This module only mirrors the
  *codes* as a code-level value set so scraped values can be validated. The
  inline enums below are asserted to match their D1 ``CHECK`` constraints by
  ``tests/python/test_reference_seed.py`` — never the other way around.
- **Immutable & versioned.** Every set is a frozen tuple keyed to
  ``REFERENCE_DATA_VERSION``; ``reference_data_fingerprint()`` gives a
  deterministic provenance hash over the whole registry.

UNKNOWN != FAIL: codes outside these sets are treated as UNKNOWN (handled
upstream by the normaliser/eligibility layer) rather than silently rejected.
"""
from __future__ import annotations

import hashlib
from typing import Final

#: Version of this reference-data set. Bumped on any membership change;
#: additive (superset) changes are permitted within a 1.x.x major line.
REFERENCE_DATA_VERSION: Final[str] = "1.0.0"

#: Stable provenance label for seed-origin attribution.
SEED_SOURCE: Final[str] = "dotacni-majak/reference-seed"

#: Applicant-type codes seeded into ``applicant_types`` by migration 0028.
#: Kept in sync with that migration (and with ``applicant-type.json`` fixture)
#: by ``tests/python/test_reference_seed.py``.
APPLICANT_TYPE_CODES: Final[tuple[str, ...]] = (
    "INDIVIDUAL",
    "LEGAL_ENTITY",
    "PUBLIC",
    "NONPROFIT",
    "FOR_PROFIT",
    "MUNICIPALITY",
    "REGION",
    "MINISTRY",
    "UNIVERSITY",
    "SCHOOL",
    "RESEARCH_ORG",
    "HEALTHCARE",
    "FOUNDATION",
    "SPORTS_CLUB",
)

#: Funding instrument kinds accepted by ``grant_call_versions.funding_instrument_type``
#: and ``funding_scenarios.instrument_type`` (migration 0014).
FUNDING_INSTRUMENT_TYPES: Final[tuple[str, ...]] = (
    "GRANT",
    "LOAN",
    "GUARANTEE",
    "EQUITY",
    "MIXED",
    "OTHER",
)

#: Grant-call lifecycle statuses accepted by ``grant_calls.current_status`` and
#: ``grant_call_versions.status`` (migration 0001).
GRANT_CALL_STATUSES: Final[tuple[str, ...]] = (
    "DRAFT",
    "ANNOUNCED",
    "PLANNED",
    "OPEN",
    "PAUSED",
    "CLOSED",
    "CANCELLED",
    "ARCHIVED",
)

#: Requirement categories accepted by ``grant_requirements.requirement_type``
#: (migration 0003).
GRANT_REQUIREMENT_TYPES: Final[tuple[str, ...]] = (
    "DOCUMENT",
    "ACTION",
    "PERMIT",
    "DECLARATION",
    "REGISTRATION",
    "APPROVAL",
    "OTHER",
)

#: Necessity levels accepted by ``grant_requirements.necessity`` (migration 0003).
GRANT_REQUIREMENT_NECESSITIES: Final[tuple[str, ...]] = (
    "REQUIRED",
    "CONDITIONAL",
    "RECOMMENDED",
)

#: Base ontology term codes — the canonical "hooks" referenced by
#: ``DATA_MODEL.md`` for the future ``ontology_terms`` table. The full ontology
#: (edges / synonyms / term-links) is populated downstream from official sources;
#: these base categories are the stable roots every other term derives from.
BASE_ONTOLOGY_TERMS: Final[tuple[str, ...]] = (
    "APPLICANT_TYPE",
    "ACTIVITY",
    "FUNDING_INSTRUMENT",
    "GEOGRAPHY",
    "TARGET_GROUP",
    "ELIGIBLE_COST",
    "ADDITIONAL_DOCUMENT",
    "SUBMISSION_DEADLINE",
)

#: All versioned registries, in a stable iteration order for fingerprinting.
_REGISTRY: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("REFERENCE_DATA_VERSION", (REFERENCE_DATA_VERSION,)),
    ("SEED_SOURCE", (SEED_SOURCE,)),
    ("APPLICANT_TYPE_CODES", APPLICANT_TYPE_CODES),
    ("FUNDING_INSTRUMENT_TYPES", FUNDING_INSTRUMENT_TYPES),
    ("GRANT_CALL_STATUSES", GRANT_CALL_STATUSES),
    ("GRANT_REQUIREMENT_TYPES", GRANT_REQUIREMENT_TYPES),
    ("GRANT_REQUIREMENT_NECESSITIES", GRANT_REQUIREMENT_NECESSITIES),
    ("BASE_ONTOLOGY_TERMS", BASE_ONTOLOGY_TERMS),
)


def reference_data_fingerprint() -> str:
    """Deterministic sha256 over the entire registry value set.

    Returns a stable provenance fingerprint: re-running with the same
    ``REFERENCE_DATA_VERSION`` and enum membership always yields the identical
    hash, so drift is detectable in logs, migration audits, and tests.
    """
    payload = "\n".join(
        "\n".join(f"{name}::{i:04d}={value}" for i, value in enumerate(values))
        for name, values in _REGISTRY
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


__all__ = [
    "REFERENCE_DATA_VERSION",
    "SEED_SOURCE",
    "APPLICANT_TYPE_CODES",
    "FUNDING_INSTRUMENT_TYPES",
    "GRANT_CALL_STATUSES",
    "GRANT_REQUIREMENT_TYPES",
    "GRANT_REQUIREMENT_NECESSITIES",
    "BASE_ONTOLOGY_TERMS",
    "reference_data_fingerprint",
]
