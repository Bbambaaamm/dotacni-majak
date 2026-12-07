"""Explainable public contract for the deterministic finance calculation.

This module exposes the *exact calculation* the :class:`FinanceEngine` performed,
with each intermediate step (inputs, scenario rate/caps, the derived grant, the
own-cash requirement and prefinancing), so the frontend can render a fully
explained breakdown — not a single opaque number.

It deliberately mirrors the explainable pattern established for eligibility
(see ``dotacni_majak_eligibility/explainable.py``) so both domains share the
same public contract shape (schema version, machine reason codes with stable
Czech labels, ``to_dict``/``to_json``/``explainable_hash``, provenance via
``evidenceId``).

Invariants preserved
--------------------
* The public contract never references internal implementation attributes that
  are not part of the deterministic model — only stable keys, outcomes, reason
  codes, values (integer minor units) and provenance.
* Missing input is NEVER silently rendered as zero: a step whose input is
  absent carries ``valueMinors: null`` and ``missingInput: true``.
* Without the scenario + project context the engine cannot reconstruct the
  intermediate derivation steps — the contract fail-closes to ``null`` step
  values rather than fabricating them.
* Money is represented as integer **minor units**; the ``valueLabelCs`` is a
  Czech-formatted rendering for accessibility only and is not the source of
  truth.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .engine import (
    FinanceEvaluation,
    FinanceStatus,
    FundingInstrumentType,
    FundingScenario,
    ProjectFinanceInput,
)

#: Version of the explainable finance public contract. Bumped only on an
#: intentional public-shape change; reason code enums may evolve alongside.
EXPLAINABLE_SCHEMA_VERSION = "1.0.0"

#: Minor unit -> whole currency (CZK has 100 halers). The finance engine is
#: currency-agnostic in storage (integer minor units) but renders a CZK label
#: because every source under Dotační maják is CZK-denominated today. If a
#: non-CZK currency is ever produced, labels fall back to the raw currency code.
_CZK = "CZK"

#: Machine status -> stable Czech label.
_STATUS_LABELS_CS: dict[FinanceStatus, str] = {
    FinanceStatus.COMPLETE: "Kompletní výpočet",
    FinanceStatus.NEEDS_INFORMATION: "Chybí informace",
    FinanceStatus.SCENARIO_NOT_APPLICABLE: "Scénář není použitelný",
    FinanceStatus.INSTRUMENT_NOT_SUPPORTED: "Nepodporovaný finanční nástroj",
    FinanceStatus.ERROR: "Chyba výpočtu",
}

#: Machine instrument type -> stable Czech label.
_INSTRUMENT_LABELS_CS: dict[FundingInstrumentType, str] = {
    FundingInstrumentType.GRANT: "Dotace",
    FundingInstrumentType.LOAN: "Úvěr",
    FundingInstrumentType.GUARANTEE: "Záruka",
    FundingInstrumentType.EQUITY: "Kapitál",
    FundingInstrumentType.MIXED: "Smíšený nástroj",
    FundingInstrumentType.OTHER: "Jiný nástroj",
}

#: Base reason codes -> stable Czech label. Prefixed codes (e.g.
#: ``INSTRUMENT_LOAN_REQUIRES_SPECIALIZED_ENGINE``) collapse to the base label,
#: so internal exception text is never echoed in the public contract.
_REASON_LABELS_CS: dict[str, str] = {
    "INSTRUMENT_NOT_SUPPORTED": "Nepodporovaný finanční nástroj",
    "CURRENCY_MISMATCH": "Měna se neshoduje",
    "SCENARIO_CONDITIONS_FAIL": "Podmínky scénáře nesplněny",
    "SCENARIO_APPLICABILITY_UNKNOWN": "Applicabilita scénáře neznámá",
    "MISSING_ELIGIBLE_COSTS": "Chybějící způsobilé náklady",
    "MISSING_INELIGIBLE_COSTS": "Chybějící nezpůsobilé náklady",
    "MISSING_NONRECOVERABLE_VAT": "Chybějící nefakturovatelná DPH",
    "MISSING_TOTAL_PROJECT_COST": "Chybějící celkem náklady projektu",
    "MISSING_SUPPORT_RATE_MAX": "Chybějící maximální míra podpory",
    "PROJECT_COST_COMPONENTS_DO_NOT_SUM_TO_TOTAL": "Součásti nákladů nerovnají celku",
    "PROJECT_COST_BELOW_MINIMUM": "Náklady pod minimem scénáře",
    "PROJECT_COST_ABOVE_MAXIMUM": "Náklady nad maximem scénáře",
    "CALCULATED_GRANT_BELOW_MINIMUM": "Vypočtená podpora pod minimem",
    "PREFINANCING_RULE_UNKNOWN": "Pravidlo předfinancování neznámé",
    "MULTIPLE_APPLICABLE_SCENARIOS": "Více použitelných scénářů",
    "NO_APPLICABLE_SCENARIO": "Žádný použitelný scénář",
    "EXPLAIN_CONTEXT_REQUIRED": "Pro rozpis výpočtu nutný kontext scénáře",
}

#: Unit of a step value. ``minor`` = integer currency minor units, ``bps`` =
#: basis points (rate), ``enum`` = categorical value (label rendered separately).
_STEP_UNIT_MINOR = "minor"
_STEP_UNIT_BPS = "bps"
_STEP_UNIT_ENUM = "enum"

#: The five user-/source-supplied input fields whose absence is reported as
#: something the applicant must supply next (``missingInfo``).
_INPUT_STEP_KEYS = (
    "eligible_costs",
    "ineligible_costs",
    "nonrecoverable_vat",
    "total_project_cost",
    "support_rate",
)

# step_key -> MISSING_* reason code carried by the engine.
_INPUT_MISSING_REASONS: dict[str, str] = {
    "eligible_costs": "MISSING_ELIGIBLE_COSTS",
    "ineligible_costs": "MISSING_INELIGIBLE_COSTS",
    "nonrecoverable_vat": "MISSING_NONRECOVERABLE_VAT",
    "total_project_cost": "MISSING_TOTAL_PROJECT_COST",
    "support_rate": "MISSING_SUPPORT_RATE_MAX",
}


def reason_label_cs(reason_code: str) -> str:
    """Map a finance reason code to a stable Czech label.

    Detailed/prefixed codes (e.g. ``INSTRUMENT_LOAN_REQUIRES_SPECIALIZED_ENGINE``)
    collapse to the base label, so internal exception text is never echoed in
    the public contract.
    """
    # The engine emits instrument-specific codes of the form
    # ``INSTRUMENT_<TYPE>_REQUIRES_SPECIALIZED_ENGINE`` (no colon separator);
    # all of them carry the same public meaning.
    if reason_code.startswith("INSTRUMENT_") and reason_code.endswith(
        "_REQUIRES_SPECIALIZED_ENGINE"
    ):
        return _REASON_LABELS_CS["INSTRUMENT_NOT_SUPPORTED"]
    for prefix, label in _REASON_LABELS_CS.items():
        if reason_code == prefix or reason_code.startswith(prefix + ":"):
            return label
    return "Neznámý důvod"


def _status_label_cs(status: FinanceStatus) -> str:
    return _STATUS_LABELS_CS.get(status, status.value)


def _instrument_label_cs(instrument: FundingInstrumentType) -> str:
    return _INSTRUMENT_LABELS_CS.get(instrument, instrument.value)


def _format_money_cs(value_minor: int, currency: str) -> str:
    """Render integer minor units as a Czech currency string for accessibility.

    The integer ``valueMinor`` is always the source of truth; this label is
    supplementary text rendering only.
    """
    if currency == _CZK:
        sign = "-" if value_minor < 0 else ""
        whole, frac = divmod(abs(value_minor), 100)
        whole_str = f"{whole:,}".replace(",", "\u00a0")  # non-breaking space
        return f"{sign}{whole_str},{frac:02d} Kč"
    # Generic fallback for any future non-CZK currency.
    return f"{value_minor} {currency}"


def _format_bps_cs(bps: int) -> str:
    return f"{bps / 100:.2f} %".replace(".", ",")


@dataclass(frozen=True, slots=True)
class ExplainableFinanceStep:
    """A single intermediate step of the finance calculation, explainable."""

    step_key: str
    label_cs: str
    unit: str
    operation: str
    value_minor: int | None
    value_label_cs: str | None
    reason_codes: tuple[str, ...]
    evidence_id: str | None
    missing_input: bool
    blocking: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "stepKey": self.step_key,
            "labelCs": self.label_cs,
            "unit": self.unit,
            "operation": self.operation,
            "valueMinor": self.value_minor,
            "valueLabelCs": self.value_label_cs,
            "reasonCodes": list(self.reason_codes),
            "evidenceId": self.evidence_id,
            "missingInput": self.missing_input,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class ExplainableFinanceEvaluation:
    """Public, explainable, deterministic finance calculation snapshot.

    Exposes every intermediate step so the frontend can present the exact
    calculation (with each intermediate step), per the M6 finance contract.
    Never references internal engine state beyond the stable public model.
    """

    schema_version: str
    id: str
    scenario_id: str | None
    currency_code: str
    instrument_type: str
    instrument_label_cs: str
    engine_version: str
    status: str
    status_label_cs: str
    input_snapshot_hash: str
    evaluated_at: str | None
    steps: tuple[ExplainableFinanceStep, ...]
    reason_codes: tuple[str, ...]
    missing_info: tuple[str, ...]
    blockers: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": self.schema_version,
            "id": self.id,
            "scenarioId": self.scenario_id,
            "currencyCode": self.currency_code,
            "instrumentType": self.instrument_type,
            "instrumentLabelCs": self.instrument_label_cs,
            "engineVersion": self.engine_version,
            "status": self.status,
            "statusLabelCs": self.status_label_cs,
            "inputSnapshotHash": self.input_snapshot_hash,
            "evaluatedAt": self.evaluated_at,
            "steps": [s.to_dict() for s in self.steps],
            "reasonCodes": list(self.reason_codes),
            "missingInfo": list(self.missing_info),
            "blockers": list(self.blockers),
        }

    def to_json(self) -> str:
        return json.dumps(
            self.to_dict(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

    def explainable_hash(self) -> str:
        """Stable hash of the explainable contract (reproducibility check).

        Computed over the contract content (``to_json``), so identical inputs
        always yield the same hash. ``explanationHash`` is intentionally NOT a
        field of the contract — it is derived on demand.
        """
        return hashlib.sha256(self.to_json().encode("utf-8")).hexdigest()


def _step(
    key: str,
    label_cs: str,
    unit: str,
    operation: str,
    value_minor: int | None,
    currency: str,
    reason_codes: tuple[str, ...] = (),
    evidence_id: str | None = None,
    missing_input: bool = False,
    blocking: bool = False,
) -> ExplainableFinanceStep:
    value_label: str | None = None
    if value_minor is not None:
        if unit == _STEP_UNIT_BPS:
            value_label = _format_bps_cs(value_minor)
        elif unit == _STEP_UNIT_ENUM:
            value_label = str(value_minor)
        else:
            value_label = _format_money_cs(value_minor, currency)
    return ExplainableFinanceStep(
        step_key=key,
        label_cs=label_cs,
        unit=unit,
        operation=operation,
        value_minor=value_minor,
        value_label_cs=value_label,
        reason_codes=reason_codes,
        evidence_id=evidence_id,
        missing_input=missing_input,
        blocking=blocking,
    )


def _input_snapshot_hash(
    project: ProjectFinanceInput | None,
    scenario: FundingScenario | None,
) -> str:
    """Deterministic hash of the evaluation inputs (fail-closed when absent)."""
    parts: dict[str, Any] = {}
    if project is not None:
        parts["project"] = {
            "currencyCode": project.currency_code,
            "totalProjectCostMinor": project.total_project_cost_minor,
            "eligibleCostsMinor": project.eligible_costs_minor,
            "ineligibleCostsMinor": project.ineligible_costs_minor,
            "nonrecoverableVatMinor": project.nonrecoverable_vat_minor,
        }
    if scenario is not None:
        parts["scenario"] = {
            "id": scenario.id,
            "currencyCode": scenario.currency_code,
            "instrumentType": scenario.instrument_type.value,
            "applicability": scenario.applicability.value,
            "supportRateMinBps": scenario.support_rate_min_bps,
            "supportRateMaxBps": scenario.support_rate_max_bps,
            "grantAmountMinMinor": scenario.grant_amount_min_minor,
            "grantAmountMaxMinor": scenario.grant_amount_max_minor,
            "projectCostMinMinor": scenario.project_cost_min_minor,
            "projectCostMaxMinor": scenario.project_cost_max_minor,
            "paymentMode": scenario.payment_mode.value,
            "advancePaymentAllowed": scenario.advance_payment_allowed,
        }
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _dedupe(seq: tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for item in seq:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def explain(
    evaluation: FinanceEvaluation,
    scenario: FundingScenario | None = None,
    project: ProjectFinanceInput | None = None,
    *,
    evaluated_at: datetime | None = None,
    evidence: dict[str, str | None] | None = None,
) -> ExplainableFinanceEvaluation:
    """Build the public explainable finance contract from a deterministic result.

    ``scenario`` and ``project`` are the inputs that produced ``evaluation``.
    They are required to reconstruct the intermediate derivation steps. When
    they are absent the contract fail-closes: derived steps (rate, calculated
    grant, etc.) are ``null`` rather than guessed, and an
    ``EXPLAIN_CONTEXT_REQUIRED`` reason is emitted.

    ``evidence`` maps a ``step_key`` to an evidence identifier (e.g. a
    FieldEvidence id) so provenance is available exactly where it is relevant.
    Absent entries are simply ``null`` — never inferred.
    """
    evidence = evidence or {}
    ev = evaluation
    status = ev.status
    reasons = ev.reason_codes
    reasons_set = set(reasons)
    currency = ev.currency_code
    instrument = ev.instrument_type

    has_context = project is not None and scenario is not None

    # Projected input values (None when context absent — never fabricated).
    elig = project.eligible_costs_minor if project is not None else None
    inelig = project.ineligible_costs_minor if project is not None else None
    vat = project.nonrecoverable_vat_minor if project is not None else None
    total = project.total_project_cost_minor if project is not None else None

    # Scenario configuration values (None when context absent).
    rate = scenario.support_rate_max_bps if scenario is not None else None
    g_max = scenario.grant_amount_max_minor if scenario is not None else None
    g_min = scenario.grant_amount_min_minor if scenario is not None else None
    s_min = scenario.project_cost_min_minor if scenario is not None else None
    s_max = scenario.project_cost_max_minor if scenario is not None else None

    steps: list[ExplainableFinanceStep] = []

    # --- Instrument type -------------------------------------------------
    instrument_unsupported = status is FinanceStatus.INSTRUMENT_NOT_SUPPORTED
    steps.append(
        _step(
            "instrument_type",
            "Finanční nástroj",
            _STEP_UNIT_ENUM,
            "scenario.instrument_type",
            value_minor=None,
            currency=currency,
            reason_codes=reasons if instrument_unsupported else (),
            evidence_id=evidence.get("instrument_type"),
            missing_input=False,
            blocking=instrument_unsupported,
        )
    )

    # --- Currency match --------------------------------------------------
    currency_mismatch = "CURRENCY_MISMATCH" in reasons_set
    steps.append(
        _step(
            "currency",
            "Měna",
            _STEP_UNIT_ENUM,
            "project.currency_code == scenario.currency_code",
            value_minor=None,
            currency=currency,
            reason_codes=("CURRENCY_MISMATCH",) if currency_mismatch else (),
            evidence_id=evidence.get("currency"),
            missing_input=False,
            blocking=currency_mismatch,
        )
    )

    # --- Input cost fields ----------------------------------------------
    input_specs = (
        ("eligible_costs", "Způsobilé náklady", "project.eligible_costs_minor", elig),
        ("ineligible_costs", "Nezpůsobilé náklady", "project.ineligible_costs_minor", inelig),
        ("nonrecoverable_vat", "Nefakturovatelná DPH", "project.nonrecoverable_vat_minor", vat),
        ("total_project_cost", "Celkem náklady projektu", "project.total_project_cost_minor", total),
    )
    for key, label, operation, value in input_specs:
        missing_reason = _INPUT_MISSING_REASONS[key]
        is_missing = missing_reason in reasons_set
        steps.append(
            _step(
                key,
                label,
                _STEP_UNIT_MINOR,
                operation,
                value_minor=value,
                currency=currency,
                reason_codes=(missing_reason,) if missing_reason in reasons_set else (),
                evidence_id=evidence.get(key),
                missing_input=is_missing,
                blocking=False,
            )
        )

    # --- Scenario applicability -----------------------------------------
    app_unknown = "SCENARIO_APPLICABILITY_UNKNOWN" in reasons_set
    conditions_fail = "SCENARIO_CONDITIONS_FAIL" in reasons_set
    steps.append(
        _step(
            "scenario_applicability",
            "Applicibilita scénáře",
            _STEP_UNIT_ENUM,
            "scenario.applicability",
            value_minor=None,
            currency=currency,
            reason_codes=(
                ("SCENARIO_APPLICABILITY_UNKNOWN",)
                if app_unknown
                else ("SCENARIO_CONDITIONS_FAIL",)
                if conditions_fail
                else ()
            ),
            evidence_id=evidence.get("scenario_applicability"),
            missing_input=app_unknown,
            blocking=conditions_fail,
        )
    )

    # --- Scenario caps / gates ------------------------------------------
    steps.append(
        _step(
            "project_cost_minimum",
            "Minimální náklady projektu",
            _STEP_UNIT_MINOR,
            "scenario.project_cost_min_minor",
            value_minor=s_min,
            currency=currency,
            reason_codes=("PROJECT_COST_BELOW_MINIMUM",)
            if "PROJECT_COST_BELOW_MINIMUM" in reasons_set
            else (),
            evidence_id=evidence.get("project_cost_minimum"),
            missing_input=False,
            blocking="PROJECT_COST_BELOW_MINIMUM" in reasons_set,
        )
    )
    steps.append(
        _step(
            "project_cost_maximum",
            "Maximální náklady projektu",
            _STEP_UNIT_MINOR,
            "scenario.project_cost_max_minor",
            value_minor=s_max,
            currency=currency,
            reason_codes=("PROJECT_COST_ABOVE_MAXIMUM",)
            if "PROJECT_COST_ABOVE_MAXIMUM" in reasons_set
            else (),
            evidence_id=evidence.get("project_cost_maximum"),
            missing_input=False,
            blocking="PROJECT_COST_ABOVE_MAXIMUM" in reasons_set,
        )
    )

    # --- Cost components sum (validation gate) --------------------------
    sum_error = "PROJECT_COST_COMPONENTS_DO_NOT_SUM_TO_TOTAL" in reasons_set
    if has_context:
        sum_value = (elig or 0) + (inelig or 0) + (vat or 0)
    else:
        sum_value = None
    steps.append(
        _step(
            "cost_components_sum",
            "Součet složek nákladů",
            _STEP_UNIT_MINOR,
            "eligible + ineligible + nonrecoverable_vat =?= total_project_cost",
            value_minor=sum_value,
            currency=currency,
            reason_codes=("PROJECT_COST_COMPONENTS_DO_NOT_SUM_TO_TOTAL",)
            if sum_error
            else (("EXPLAIN_CONTEXT_REQUIRED",) if not has_context else ()),
            evidence_id=evidence.get("cost_components_sum"),
            missing_input=False,
            blocking=sum_error,
        )
    )

    # --- Support rate ---------------------------------------------------
    rate_missing = "MISSING_SUPPORT_RATE_MAX" in reasons_set
    steps.append(
        _step(
            "support_rate",
            "Maximální míra podpory",
            _STEP_UNIT_BPS,
            "scenario.support_rate_max_bps",
            value_minor=rate,
            currency=currency,
            reason_codes=("MISSING_SUPPORT_RATE_MAX",) if rate_missing else (),
            evidence_id=evidence.get("support_rate"),
            missing_input=rate_missing,
            blocking=False,
        )
    )

    # --- Calculated grant (raw, before cap) -----------------------------
    # eligible * rate // 10000
    if (
        has_context
        and status is FinanceStatus.COMPLETE
        and not rate_missing
        and rate is not None
        and elig is not None
    ):
        calculated = elig * rate // 10_000
    else:
        calculated = None
    steps.append(
        _step(
            "calculated_grant",
            "Vypočtená podpora (hrubá)",
            _STEP_UNIT_MINOR,
            "eligible_costs * support_rate_max_bps // 10000",
            value_minor=calculated,
            currency=currency,
            reason_codes=reasons if calculated is None else (),
            evidence_id=evidence.get("calculated_grant"),
            missing_input=False,
            blocking=False,
        )
    )

    # --- Grant cap (scenario.maximum, not a failing gate) ---------------
    steps.append(
        _step(
            "grant_cap",
            "Strop výše dotace",
            _STEP_UNIT_MINOR,
            "scenario.grant_amount_max_minor",
            value_minor=g_max,
            currency=currency,
            reason_codes=() if g_max is not None else (),
            evidence_id=evidence.get("grant_cap"),
            missing_input=False,
            blocking=False,
        )
    )

    # --- Grant minimum gate ---------------------------------------------
    steps.append(
        _step(
            "grant_minimum",
            "Minimální výše dotace",
            _STEP_UNIT_MINOR,
            "scenario.grant_amount_min_minor",
            value_minor=g_min,
            currency=currency,
            reason_codes=("CALCULATED_GRANT_BELOW_MINIMUM",)
            if "CALCULATED_GRANT_BELOW_MINIMUM" in reasons_set
            else (),
            evidence_id=evidence.get("grant_minimum"),
            missing_input=False,
            blocking="CALCULATED_GRANT_BELOW_MINIMUM" in reasons_set,
        )
    )

    # --- Max grant (after cap) ------------------------------------------
    max_grant = ev.max_grant_minor
    steps.append(
        _step(
            "max_grant",
            "Maximální výše dotace (po stropu)",
            _STEP_UNIT_MINOR,
            "min(calculated_grant, grant_cap) if cap else calculated_grant",
            value_minor=max_grant,
            currency=currency,
            reason_codes=reasons if max_grant is None and status is not FinanceStatus.COMPLETE else (),
            evidence_id=evidence.get("max_grant"),
            missing_input=False,
            blocking=False,
        )
    )

    # --- Own eligible contribution --------------------------------------
    own = ev.own_eligible_contribution_minor
    steps.append(
        _step(
            "own_eligible_contribution",
            "Vlastní podíl (z působilých nákladů)",
            _STEP_UNIT_MINOR,
            "eligible_costs - max_grant",
            value_minor=own,
            currency=currency,
            reason_codes=reasons if own is None and status is not FinanceStatus.COMPLETE else (),
            evidence_id=evidence.get("own_eligible_contribution"),
            missing_input=False,
            blocking=False,
        )
    )

    # --- Minimum real cash requirement ----------------------------------
    min_cash = ev.minimum_real_cash_requirement_minor
    steps.append(
        _step(
            "minimum_real_cash_requirement",
            "Minimální vlastní peníze (celkem)",
            _STEP_UNIT_MINOR,
            "own_eligible + ineligible + nonrecoverable_vat",
            value_minor=min_cash,
            currency=currency,
            reason_codes=reasons if min_cash is None and status is not FinanceStatus.COMPLETE else (),
            evidence_id=evidence.get("minimum_real_cash_requirement"),
            missing_input=False,
            blocking=False,
        )
    )

    # --- Minimum prefinancing -------------------------------------------
    prefinancing = ev.minimum_prefinancing_requirement_minor
    prefinancing_warning = "PREFINANCING_RULE_UNKNOWN" in reasons_set
    steps.append(
        _step(
            "minimum_prefinancing_requirement",
            "Minimální předfinancování",
            _STEP_UNIT_MINOR,
            "total_project_cost if reimbursement & no advance else None",
            value_minor=prefinancing,
            currency=currency,
            reason_codes=("PREFINANCING_RULE_UNKNOWN",) if prefinancing_warning else (),
            evidence_id=evidence.get("minimum_prefinancing_requirement"),
            missing_input=prefinancing is None and not prefinancing_warning,
            blocking=False,
        )
    )

    # --- Derived aggregates ---------------------------------------------
    # missing_info = input fields the applicant must still supply.
    missing_info = _dedupe(
        tuple(
            s.step_key
            for s in steps
            if s.missing_input
            and s.step_key in _INPUT_STEP_KEYS
            and not s.blocking
        )
    )
    # blockers = steps causing a terminal/failing outcome (not user inputs).
    blockers = _dedupe(
        tuple(s.step_key for s in steps if s.blocking)
    )

    snap_hash = _input_snapshot_hash(project, scenario)

    # Without context the derivation cannot be shown; signal it rather than
    # fabricating step values.
    if not has_context and "EXPLAIN_CONTEXT_REQUIRED" not in reasons:
        reasons = (*reasons, "EXPLAIN_CONTEXT_REQUIRED")

    if isinstance(evaluated_at, datetime):
        at: str | None = evaluated_at.isoformat()
    elif isinstance(evaluated_at, str):
        at = evaluated_at
    else:
        at = None

    contract = ExplainableFinanceEvaluation(
        schema_version=EXPLAINABLE_SCHEMA_VERSION,
        id=f"eval:{ev.scenario_id or 'unspecified'}:{snap_hash[:16]}",
        scenario_id=ev.scenario_id,
        currency_code=currency,
        instrument_type=instrument.value,
        instrument_label_cs=_instrument_label_cs(instrument),
        engine_version=ev.engine_version,
        status=status.value,
        status_label_cs=_status_label_cs(status),
        input_snapshot_hash=snap_hash,
        evaluated_at=at,
        steps=tuple(steps),
        reason_codes=reasons,
        missing_info=missing_info,
        blockers=blockers,
    )
    return contract
