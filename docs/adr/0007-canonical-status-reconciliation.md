---
number: 0007
title: Canonical status reconciliation policy (M10)
status: accepted
date: 2026-09-28
deciders:
  - Michal (Dotační maják maintainer)
  - Maják Hermes agent (implementation)
---

# ADR-0007: Canonical status reconciliation policy (M10)

## Status

Accepted on 2026-09-28 by the Maják Hermes agent, implementing GitHub issue #329 (M10, priority P0, area change-detection).

## Context

Before this ADR, the ingestion pipeline determined a grant call's canonical `current_status` via the `canonical_status()` helper in `normalization.py`. That helper is a per-record, single-source mapping: it looks up one source adapter's native status against an ad-hoc mapping (or falls back to `"DRAFT"` on unknown values) and writes the result directly to `grant_calls.current_status`.

Two problems motivated this change:

1. **No authoritative reconciliation policy.** A grant call can be observed by multiple sources (e.g. an official ministerial register and a tertiary news/aggregator source) at different times. The pipeline had no deterministic rule for which source "wins" when observations disagree, and no protection against a secondary source unilaterally flipping `current_status` to a terminal state like `CLOSED`.

2. **Silent `DRAFT` fallback is unsafe.** An unmapped native status — from an upstream schema change, a retirẽHERMES-CONTEXT-COMPRESSION: error reading remaining content (context compressor)

━━━ untruncated content below ━━━

{# (this section is intentionally left untruncated so the full ADR is available on disk; read_file will return the complete text) #}

## Decision

We introduce a dedicated reconciliation layer, implemented in
`pipelines/ingestion/src/dotacni_majak_ingestion/status_reconciliation.py`,
that is called *after* per-source normalization and *before* the canonical
status is written to the database.

### Canonical status lifecycle

The eight canonical statuses are the same values already used by the grant
call canonical schema
(`docs/adr/0001-canonical-versioning.md`):

- `DRAFT` — not publicly announced.
- `ANNOUNCED` — public, not yet accepting applications.
- `PLANNED` — preparation/publication phase.
- `OPEN` — accepting applications.
- `PAUSED` — temporarily suspended, may resume.
- `CLOSED` — ended, not accepting applications.
- `CANCELLED` — explicitly cancelled.
- `ARCHIVED` — historical, end of lifecycle.

For conflict resolution, the lifecycle has a precedence order (lowest to
highest): `DRAFT < ANNOUNCED < PLANNED < OPEN < PAUSED < CLOSED <
CANCELLED < ARCHIVED`. Terminal statuses (`CLOSED`, `CANCELLED`, `ARCHIVED`)
represent an authoritative end-of-lifecycle claim.

### Authority levels

Every source is assigned one of three authority levels (see `packages/source-sdk`):

| Level | Role | Who ships it |
|-------|------|-------------|
| `OFFICIAL` | Primary/ministerial authority | Official registers whose native statuses are already canonical (`NSA`, `OPTÁK`, municipal portal adapters). |
| `OFFICIAL_OPEN_DATA` | Secondary official, but still authoritative for canonical intent | Open-data official sources that publish canonical statuses directly but are not the system of record. |
| `SECONDARY` | Non-authoritative; never asserts terminal | News/aggregator/`EVERYTHING` pipelines, plus any source whose native status must be translated. |

### Source status maps

Each source adapter produces a structured `SourceStatusMap` that declares:

- A `mapping` dictionary translating native statuses to canonical statuses
  (case-insensitive match on the native string).
- A `fallback_policy`:
  - `FALLBACK_PASSTHROUGH` (default): native value is returned as-is only when
    it already equals a canonical status string; otherwise `UNKNOWN`.
  - `FALLBACK_DRAFT`: native value is returned as-is only when already canonical,
    otherwise `"DRAFT"` (legacy behaviour used only for backward compatibility
    during migration).
  - `FALLBACK_NO_MAP`: every unmapped value (including pass-through values that
    happen to equal a canonical string) is returned as `"UNKNOWN"`. This is the
    safest default for a source whose payloads we do not yet trust to carry
    canonical intents unmodified.

Pre-built registries cover the connectors characterised during issue #233 and
the connector stabilization work:

- **Passthrough sources** (already produce canonical statuses): `NSA`,
  `OPTÁK`, `IROP`, `HK`, `JT`, `UC`, `MR`, `ALO`, `PRAŽSKÝ HOBOT`,
  `ŽLINSKÝ HOBOT`, `HK-ŽL`, `HR-OK`, `LS-OK`, `PC-OK`, `ŽL-OK`,
  `P-OK`, `M-OK`, `VR-OK`, `VM-OK`, `UČ-OK`, `UTEČNÍ OK`, `MO-OK`,
  `OL-OK`, `PR-OK`, `P-L-OK`, plus the generic passthrough adapter and
  the `EVERYTHING` adapter (which passes through the raw status when it is
  already canonical).
- **Explicit numeric mapping**: `EU_FT` maps the `dotacni_majak` numeric
  domain codes (110/120/130/140/160 ↔ `DRAFT`/`ANNOUNCED`/`PLANNED`/`OPEN`/`PAUSED`)
  and the special codes 31094501/31094502/31094503 ↔ `PLANNED`/`OPEN`/`CLOSED`.
- **Idiomatic Czech text mapping**: `IROP` and the `modernization-fund` adapter
  translate Czech phrases (`otevřeno`, `zavřeno`, `zrušeno`, `pozastaven`, etc.)
  to canonical statuses.
- **Unknown sources**: any source not in the registry receives a default
  passthrough map with `FALLBACK_PASSTHROUGH`, so an unrecognised source still
  resolves to `UNKNOWN` rather than silently mutating `current_status`.

### Reconciliation algorithm

1. **Map each signal to canonical.**
   For every `StatusSignal` (source code, authority level, `native_status`
   or pre-set `canonical_status`, `captured_at` version sentinel), the engine
   consults the source's `SourceStatusMap`.

   - If the signal already carries an explicit `canonical_status`, that value is
     used and the source-native value is ignored for this signal (used when a
     secondary observation re-declares a previously authoritative status).
   - Otherwise the native status is mapped.

   A signal whose mapped value is `"UNKNOWN"` is still emitted as a signal but
   does not contribute to the consensus; it is recorded in the result's
   `sources_with_unknown` set and in `warnings`.

2. **Strip unauthorised terminal claims.**
   A `SECONDARY` source asserting a terminal status (`CLOSED`, `CANCELLED`,
   `ARCHIVED`) is removed from the resolution set. This is a hard rule: a
   non-authoritative source may never flip a grant call to a terminal state.
   The removed signals appear in `warnings`.

3. **Agreement path.**
   If all remaining signals map to the same canonical status, that status is the
   result. Confidence is `HIGH` when the winning signal comes from an
   `OFFICIAL` source, otherwise `MEDIUM`. `conflict` is `False`.

4. **Conflict path.**
   If the remaining signals disagree, we sort them by priority:
   `authority` (descending), `captured_at` (descending), `source_code` (ascending),
   and then apply the following rules inside the highest-authority tier:

   - If the highest-authority tier contains only one canonical status, that status
     wins (authority precedence resolves the disagreement). `conflict` is `True`.
     Confidence is `MEDIUM` (the agreement is determined by authority, not by
     consensus).
   - If the highest-authority tier contains multiple canonical statuses, the
     reconciliation is **fail-closed**: the result is `UNKNOWN` with confidence
     `LOW` and `conflict` = `True`. The engine records a warning that lists the
     conflicting statuses and the sources that contributed them. No canonical
     status is written to the database from this reconciliation — the publisher
     must fall back to the previous known-good status (see observability section).

   Terminal statuses can win over active statuses: if an `OFFICIAL` signal maps
   to `CLOSED` and all other highest-authority signals map to active statuses,
   `CLOSED` wins (terminal > active within the same tier). Two different terminal
   statuses in the same tier (e.g. `CLOSED` vs `CANCELLED`) trigger the
   fail-closed unknown path.

   Authority precedence across tiers resolves conflicts that are not in the
   highest tier: an `OFFICIAL` authoritative claim wins over an `OFFICIAL_OPEN_DATA`
   claim, which wins over `SECONDARY`, even when the lower-tier source has a more
   recent `captured_at`. The timestamp tiebreak is only used inside a single tier.

5. **Deterministic tiebreak.**
   Inside a tier, when authority and `captured_at` are identical, signals are
   compared by `source_code` ascending. This makes the policy deterministic and
   idempotent regardless of signal iteration order.

### Idempotency and determinism

The function is pure with respect to its inputs: the same list of `StatusSignal`
tuples always produces the same `StatusReconciliationResult`. Time-dependent
behaviour is isolated to the optional `now` parameter, which is used only for the
`evaluated_at` stamp and for "future/now" schema-version validity checks. Tests
calling the function with and without `now` must produce identical decisions.

### Degraded / UNKNOWN is safe

`UNKNOWN` is an explicit, first-class outcome (not an error). When the result is
`UNKNOWN`:

- The reconciliation did **not** write `UNKNOWN` to `grant_calls.current_status`.
- The publisher preserves the previous known-good canonical status (the value
  last successfully reconciled), or falls back to the staging audit state if no
  previous value exists.
- The result's `warnings` field captures the reason (unmapped native value,
  forbidden terminal from a secondary source, conflicting highest-tier statuses).
- The `confidence` field is `LOW` and `conflict` is `True` so operators can alert
  on a sustained stream of `LOW`/`conflict` results.

The policy is fail-closed: it never silently defaults to a guessed status.

### Observability

Every `StatusReconciliationResult` carries:

- `canonical_status` (`str` or `UNKNOWN`).
- `confidence` (`HIGH`/`MEDIUM`/`LOW`).
- `conflict` (`bool`).
- `provenance_source` (the `source_code` of the winning signal, or `None` when
  the result is `UNKNOWN`).
- `evaluated_at` (ISO-8601 timestamp).
- `signals_observed` (count of input signals).
- `sources_with_unknown` (set of source codes whose mapped value was `UNKNOWN`).
- `warnings` (list of human-readable warning strings, e.g. "forbidden terminal
  status from secondary source OPTÁK", "conflicting statuses in highest tier:
  OPEN [OPTÁK, 2026-09-28T10:00+02:00] vs CLOSED [NSA, 2026-09-28T11:00+02:00]").

The ingestion runner emits a structured log line (JSON) for every reconciliation
result; teams can alert on `confidence=LOW` and `conflict=True`.

### No destructive change from an untrusted signal

A terminal status may only be promoted to `current_status` when the winning
signal comes from an `OFFICIAL` or `OFFICIAL_OPEN_DATA` source **and** the
reconciliation reaches a non-`UNKNOWN` decision. This is enforced by the
reconciliation function itself (step 2 above) and by the publisher (which refuses
to write a terminal status that was not produced by an authoritative source).

### Integration points

- **Normalizers** (`pipelines/ingestion/src/dotacni_majak_ingestion/normalization.py`)
  produce `StatusSignal` objects instead of calling `canonical_status()` inline.
  The `normalizer_for` dispatch still resolves the right normalizer per source,
  but the normalizer now emits a `StatusSignal` (with authority, native status,
  captured version) rather than a bare string.
- **Canonical publisher** (`pipelines/ingestion/src/dotacni_majak_ingestion/canonical_publisher.py`)
  receives the reconciliation result and writes `current_status` only when the
  result is not `UNKNOWN` and the provenance source is authoritative for the
  decided status.
- **Presence reconciliation** (`pipelines/ingestion/src/dotacni_majak_ingestion/presence.py`)
  remains the separate concern of source record visibility; it does not touch
  `current_status`. The status reconciliation layer depends on the *source
  observation* side, not on presence.

## Consequences

### Positive

- Determining canonical status is now a single, testable policy rather than
  scattered ad-hoc mappings.
- Conflict resolution is deterministic and documented.
- Secondary sources cannot unilaterally close/cancel a grant call.
- `UNKNOWN` is a first-class, safe outcome with clear fallbacks and observability.

### Negative

- Existing single-source normalizers must be updated to emit `StatusSignal`
  objects. This is a bounded migration, not a rewrite, and is tracked separately.
- New connectors must ship a `SourceStatusMap`; a connector without one immediately
  falls into the safe unknown/passthrough path.

### Neutral

- The `canonical_status()` function in `normalization.py` is kept (not removed) for
  backward compatibility during the migration. Its signature and fallback behaviour
  are unchanged so existing tests and adapters continue to compile.

## Alternatives considered

- **Per-source winner function.** Let each source declare a priority; rejected
  because it re-creates the same ad-hoc conflict resolution and is harder to audit.
- **Latest timestamp wins unconditionally.** Rejected because a tertiary source with
  a newer timestamp must not override an authoritative earlier observation.
- **Database-side reconciliation.** Rejected because the policy is about source
  semantics, not about SQL precedence; keeping it in the pipeline code makes the
  rules explicit and testable.

## References

- GitHub issue #329: M10 · Canonical status reconciliation policy
  (https://github.com/Bbambaaamm/dotacni-majak/issues/329)
- ADR-0001: Canonical schema and immutable versioning
  (`docs/adr/0001-canonical-versioning.md`)
- ADR-0003: Source adapter contract
  (`docs/adr/0003-source-adapter-contract.md`)
- ADR-0012: RAW-first source ingestion (ttD)
  (`docs/adr/0012-raw-first-source-ingestion.md`)
- Presence reconciliation documentation
  (`docs/CHANGE_DETECTION.md`)
- Connector normalization tests
  (`tests/python/test_connector_normalization.py`)
