import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "finance" / "src"))

from dotacni_majak_finance import (  # noqa: E402
    EXPLAINABLE_SCHEMA_VERSION,
    ExplainableFinanceEvaluation,
    FinanceEngine,
    FinanceStatus,
    FundingInstrumentType,
    FundingScenario,
    PaymentMode,
    ProjectFinanceInput,
    ScenarioApplicability,
    explain,
    reason_label_cs,
)


def czk(value: int) -> int:
    """Convert whole CZK to minor units."""
    return value * 100


def step_by_key(steps, key):
    for s in steps:
        if s.step_key == key:
            return s
    raise AssertionError(f"step {key!r} not found in breakdown")


BASE_PROJECT = ProjectFinanceInput(
    currency_code="CZK",
    total_project_cost_minor=czk(4_000_000),
    eligible_costs_minor=czk(3_500_000),
    ineligible_costs_minor=czk(400_000),
    nonrecoverable_vat_minor=czk(100_000),
)
BASE_SCENARIO = FundingScenario(
    id="sports-90",
    currency_code="CZK",
    support_rate_max_bps=9000,
)


class ExplainableContractTest(unittest.TestCase):
    def setUp(self):
        self.engine = FinanceEngine()
        self.project = BASE_PROJECT
        self.scenario = BASE_SCENARIO

    def test_main_scenario_deterministic_and_explainable(self):
        evaluation = self.engine.evaluate(self.project, self.scenario)
        explained = explain(evaluation, self.scenario, self.project)

        # Deterministic outcome.
        self.assertEqual(evaluation.status, FinanceStatus.COMPLETE)
        self.assertEqual(explained.status, FinanceStatus.COMPLETE.value)

        # Every intermediate step is present and matches the engine outputs.
        self.assertEqual(
            step_by_key(explained.steps, "max_grant").value_minor,
            evaluation.max_grant_minor,
        )
        self.assertEqual(
            step_by_key(explained.steps, "own_eligible_contribution").value_minor,
            evaluation.own_eligible_contribution_minor,
        )
        self.assertEqual(
            step_by_key(explained.steps, "minimum_real_cash_requirement").value_minor,
            evaluation.minimum_real_cash_requirement_minor,
        )
        self.assertEqual(
            step_by_key(explained.steps, "eligible_costs").value_minor,
            czk(3_500_000),
        )
        # The raw calculated grant (before cap) is exposed as a step.
        calculated = step_by_key(explained.steps, "calculated_grant")
        self.assertEqual(calculated.value_minor, czk(3_150_000))
        self.assertEqual(
            calculated.operation,
            "eligible_costs * support_rate_max_bps // 10000",
        )

        # Deterministic serialization + stable explainable hash.
        payload_a = json.loads(explained.to_json())
        payload_b = json.loads(explained.to_json())
        self.assertEqual(payload_a, payload_b)
        self.assertEqual(explained.explainable_hash(), explained.explainable_hash())

        # Version identifiers present.
        self.assertEqual(explained.schema_version, EXPLAINABLE_SCHEMA_VERSION)
        self.assertEqual(explained.engine_version, "finance-v1")
        self.assertEqual(explained.scenario_id, "sports-90")
        self.assertTrue(explained.input_snapshot_hash)

        # No gaps.
        self.assertEqual(explained.missing_info, ())
        self.assertEqual(explained.blockers, ())

    def test_support_rate_exposed_as_bps_with_czech_label(self):
        evaluation = self.engine.evaluate(self.project, self.scenario)
        explained = explain(evaluation, self.scenario, self.project)
        rate = step_by_key(explained.steps, "support_rate")
        self.assertEqual(rate.unit, "bps")
        self.assertEqual(rate.value_minor, 9000)
        self.assertEqual(rate.value_label_cs, "90,00 %")

    def test_cost_components_sum_matches_engine_example(self):
        evaluation = self.engine.evaluate(self.project, self.scenario)
        explained = explain(evaluation, self.scenario, self.project)
        total = step_by_key(explained.steps, "total_project_cost")
        summed = step_by_key(explained.steps, "cost_components_sum")
        self.assertEqual(total.value_minor, summed.value_minor)

    def test_grant_cap_exposed_separately_from_calculated_grant(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(4_000_000),
            eligible_costs_minor=czk(4_000_000),
            ineligible_costs_minor=0,
            nonrecoverable_vat_minor=0,
        )
        scenario = FundingScenario(
            id="capped",
            currency_code="CZK",
            support_rate_max_bps=9000,
            grant_amount_max_minor=czk(2_000_000),
        )
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)

        calculated = step_by_key(explained.steps, "calculated_grant")
        cap = step_by_key(explained.steps, "grant_cap")
        max_grant = step_by_key(explained.steps, "max_grant")

        # Hrubá podpora před stropem.
        self.assertEqual(calculated.value_minor, czk(3_600_000))
        # Strop je explicitně viditelný.
        self.assertEqual(cap.value_minor, czk(2_000_000))
        # Finální výše je omezená stropem.
        self.assertEqual(max_grant.value_minor, czk(2_000_000))

    def test_reimbursement_prefinancing_exposed(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(4_000_000),
            eligible_costs_minor=czk(3_500_000),
            ineligible_costs_minor=czk(500_000),
            nonrecoverable_vat_minor=0,
        )
        scenario = FundingScenario(
            id="refund",
            currency_code="CZK",
            support_rate_max_bps=9000,
            payment_mode=PaymentMode.REIMBURSEMENT,
            advance_payment_allowed=False,
        )
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)
        prefinancing = step_by_key(explained.steps, "minimum_prefinancing_requirement")
        self.assertEqual(prefinancing.value_minor, czk(4_000_000))


class MissingInputContractTest(unittest.TestCase):
    def setUp(self):
        self.engine = FinanceEngine()

    def test_missing_vat_does_not_silently_become_zero(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(4_000_000),
            eligible_costs_minor=czk(3_500_000),
            ineligible_costs_minor=czk(500_000),
            nonrecoverable_vat_minor=None,
        )
        scenario = FundingScenario(
            id="s", currency_code="CZK", support_rate_max_bps=9000,
        )
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)

        self.assertEqual(explained.status, FinanceStatus.NEEDS_INFORMATION.value)
        vat_step = step_by_key(explained.steps, "nonrecoverable_vat")
        self.assertIsNone(vat_step.value_minor)
        self.assertTrue(vat_step.missing_input)
        self.assertIn("MISSING_NONRECOVERABLE_VAT", vat_step.reason_codes)
        # Derived steps that depend on VAT are null, never silently zero.
        min_cash = step_by_key(explained.steps, "minimum_real_cash_requirement")
        self.assertIsNone(min_cash.value_minor)
        # The applicant is told exactly which input to supply.
        self.assertIn("nonrecoverable_vat", explained.missing_info)
        self.assertNotIn("nonrecoverable_vat", explained.blockers)

    def test_missing_eligible_costs_reports_input(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(4_000_000),
            eligible_costs_minor=None,
            ineligible_costs_minor=czk(400_000),
            nonrecoverable_vat_minor=czk(100_000),
        )
        evaluation = self.engine.evaluate(project, BASE_SCENARIO)
        explained = explain(evaluation, BASE_SCENARIO, project)
        elig = step_by_key(explained.steps, "eligible_costs")
        self.assertIsNone(elig.value_minor)
        self.assertTrue(elig.missing_input)
        self.assertIn("MISSING_ELIGIBLE_COSTS", elig.reason_codes)
        self.assertIn("eligible_costs", explained.missing_info)

    def test_missing_support_rate_reports_input(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(4_000_000),
            eligible_costs_minor=czk(3_500_000),
            ineligible_costs_minor=czk(400_000),
            nonrecoverable_vat_minor=czk(100_000),
        )
        # No support_rate_max_bps -> engine returns NEEDS_INFORMATION.
        scenario = FundingScenario(id="no-rate", currency_code="CZK")
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)
        rate = step_by_key(explained.steps, "support_rate")
        self.assertTrue(rate.missing_input)
        self.assertIn("MISSING_SUPPORT_RATE_MAX", rate.reason_codes)
        self.assertIn("support_rate", explained.missing_info)


class ErrorAndGateContractTest(unittest.TestCase):
    def setUp(self):
        self.engine = FinanceEngine()

    def test_currency_mismatch_is_explicit_error(self):
        project = ProjectFinanceInput(
            currency_code="EUR",
            total_project_cost_minor=1,
            eligible_costs_minor=1,
            ineligible_costs_minor=0,
            nonrecoverable_vat_minor=0,
        )
        scenario = FundingScenario(id="czk-only", currency_code="CZK", support_rate_max_bps=9000)
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)
        self.assertEqual(explained.status, FinanceStatus.ERROR.value)
        currency_step = step_by_key(explained.steps, "currency")
        self.assertTrue(currency_step.blocking)
        self.assertIn("CURRENCY_MISMATCH", currency_step.reason_codes)
        self.assertIn("currency", explained.blockers)

    def test_component_sum_mismatch_is_error(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(4_000_000),
            eligible_costs_minor=czk(3_500_000),
            ineligible_costs_minor=czk(600_000),
            nonrecoverable_vat_minor=0,
        )
        evaluation = self.engine.evaluate(project, BASE_SCENARIO)
        explained = explain(evaluation, BASE_SCENARIO, project)
        self.assertEqual(explained.status, FinanceStatus.ERROR.value)
        summed = step_by_key(explained.steps, "cost_components_sum")
        # Sum (3.5M + 0.6M = 4.1M) does not equal total (4.0M).
        self.assertEqual(summed.value_minor, czk(4_100_000))
        self.assertTrue(summed.blocking)
        self.assertIn("cost_components_sum", explained.blockers)

    def test_project_cost_below_minimum_is_not_applicable(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(2_000_000),
            eligible_costs_minor=czk(2_000_000),
            ineligible_costs_minor=0,
            nonrecoverable_vat_minor=0,
        )
        scenario = FundingScenario(
            id="min-3m", currency_code="CZK", support_rate_max_bps=8000,
            project_cost_min_minor=czk(3_000_000),
        )
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)
        self.assertEqual(explained.status, FinanceStatus.SCENARIO_NOT_APPLICABLE.value)
        gate = step_by_key(explained.steps, "project_cost_minimum")
        self.assertEqual(gate.value_minor, czk(3_000_000))
        self.assertTrue(gate.blocking)
        self.assertIn("PROJECT_COST_BELOW_MINIMUM", gate.reason_codes)

    def test_project_cost_above_maximum_is_not_applicable(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(10_000_000),
            eligible_costs_minor=czk(10_000_000),
            ineligible_costs_minor=0,
            nonrecoverable_vat_minor=0,
        )
        scenario = FundingScenario(
            id="max-5m", currency_code="CZK", support_rate_max_bps=8000,
            project_cost_max_minor=czk(5_000_000),
        )
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)
        self.assertEqual(explained.status, FinanceStatus.SCENARIO_NOT_APPLICABLE.value)
        gate = step_by_key(explained.steps, "project_cost_maximum")
        self.assertEqual(gate.value_minor, czk(5_000_000))
        self.assertTrue(gate.blocking)
        self.assertIn("PROJECT_COST_ABOVE_MAXIMUM", gate.reason_codes)

    def test_calculated_grant_below_minimum_is_blocking(self):
        # Eligible 200 000 Kč, rate 50 % → 100 000 Kč raw, but scenario
        # requires at least 150 000 Kč → SCENARIO_NOT_APPLICABLE.
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(200_000),  # = eligible + 0 + 0
            eligible_costs_minor=czk(200_000),
            ineligible_costs_minor=0,
            nonrecoverable_vat_minor=0,
        )
        scenario = FundingScenario(
            id="grant-min", currency_code="CZK", support_rate_max_bps=5000,
            grant_amount_min_minor=czk(150_000),
        )
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)
        self.assertEqual(explained.status, FinanceStatus.SCENARIO_NOT_APPLICABLE.value)
        gate = step_by_key(explained.steps, "grant_minimum")
        self.assertEqual(gate.value_minor, czk(150_000))
        self.assertTrue(gate.blocking)
        self.assertIn("CALCULATED_GRANT_BELOW_MINIMUM", gate.reason_codes)

    def test_non_grant_instrument_does_not_use_grant_calculator(self):
        project = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(10_000_000),
            eligible_costs_minor=czk(10_000_000),
            ineligible_costs_minor=0,
            nonrecoverable_vat_minor=0,
        )
        scenario = FundingScenario(
            id="nrb-guarantee", currency_code="CZK",
            instrument_type=FundingInstrumentType.GUARANTEE,
            support_rate_max_bps=7000,
        )
        evaluation = self.engine.evaluate(project, scenario)
        explained = explain(evaluation, scenario, project)
        self.assertEqual(
            explained.status, FinanceStatus.INSTRUMENT_NOT_SUPPORTED.value
        )
        instr = step_by_key(explained.steps, "instrument_type")
        self.assertTrue(instr.blocking)
        self.assertEqual(explained.instrument_type, FundingInstrumentType.GUARANTEE.value)
        self.assertEqual(explained.instrument_label_cs, "Záruka")
        # No monetary step is ever fabricated for a non-grant instrument.
        for key in ("calculated_grant", "max_grant", "own_eligible_contribution",
                    "minimum_real_cash_requirement"):
            self.assertIsNone(step_by_key(explained.steps, key).value_minor)
        self.assertIn("instrument_type", explained.blockers)


class EvidenceAndAccessibilityContractTest(unittest.TestCase):
    def setUp(self):
        self.engine = FinanceEngine()

    def test_evidence_id_attaches_to_relevant_step(self):
        evaluation = self.engine.evaluate(BASE_PROJECT, BASE_SCENARIO)
        evidence = {"eligible_costs": "fe-001", "max_grant": "fe-002"}
        explained = explain(evaluation, BASE_SCENARIO, BASE_PROJECT, evidence=evidence)
        self.assertEqual(
            step_by_key(explained.steps, "eligible_costs").evidence_id, "fe-001"
        )
        self.assertEqual(
            step_by_key(explained.steps, "max_grant").evidence_id, "fe-002"
        )
        # Absent evidence is explicitly null, never inferred.
        self.assertIsNone(
            step_by_key(explained.steps, "own_eligible_contribution").evidence_id
        )

    def test_money_steps_carry_czech_text_label(self):
        evaluation = self.engine.evaluate(BASE_PROJECT, BASE_SCENARIO)
        explained = explain(evaluation, BASE_SCENARIO, BASE_PROJECT)
        grant = step_by_key(explained.steps, "max_grant")
        # money steps carry a Czech non-breaking-space-formatted label.
        cs = step_by_key(explained.steps, "max_grant").value_label_cs
        # format uses non-breaking spaces (\u00a0) for digit groups; assert
        # only the rough shape with the currency suffix to be localised-safe.
        self.assertTrue(
            cs.endswith(" Kč"), cs
        )
        self.assertIn("3", cs)

    def test_to_dict_camel_case_contract(self):
        evaluation = self.engine.evaluate(BASE_PROJECT, BASE_SCENARIO)
        payload = explain(evaluation, BASE_SCENARIO, BASE_PROJECT).to_dict()
        self.assertEqual(payload["schemaVersion"], EXPLAINABLE_SCHEMA_VERSION)
        self.assertEqual(payload["status"], FinanceStatus.COMPLETE.value)
        self.assertEqual(payload["instrumentType"], "GRANT")
        for step in payload["steps"]:
            for key in ("stepKey", "labelCs", "unit", "operation", "valueMinor",
                        "valueLabelCs", "reasonCodes", "evidenceId",
                        "missingInput", "blocking"):
                self.assertIn(key, step)


class ReasonLabelCollapsingTest(unittest.TestCase):
    def test_detailed_instrument_error_collapses_to_base_label(self):
        self.assertEqual(
            reason_label_cs("INSTRUMENT_LOAN_REQUIRES_SPECIALIZED_ENGINE"),
            reason_label_cs("INSTRUMENT_NOT_SUPPORTED"),
        )

    def test_missing_cost_collapses(self):
        self.assertEqual(
            reason_label_cs("MISSING_ELIGIBLE_COSTS"),
            "Chybějící způsobilé náklady",
        )

    def test_unknown_reason_yields_safe_label(self):
        label = reason_label_cs("UNKNOWN_REASON_CODE")
        self.assertTrue(label)
        self.assertNotIn("UNKNOWN_REASON_CODE", label)


class FailClosedContextTest(unittest.TestCase):
    def setUp(self):
        self.engine = FinanceEngine()

    def test_without_scenario_and_project_no_step_values_fabricated(self):
        evaluation = self.engine.evaluate(BASE_PROJECT, BASE_SCENARIO)
        evaluated_at = "2026-09-28T12:00:00+02:00"
        # Fail-closed: no context means the derivation cannot be shown.
        explained = explain(evaluation, evidence={"max_grant": "fe-x"},
                           evaluated_at=evaluated_at)
        # financial-engine reason codes carry the derivation status; only
        # neutral codes get the context signal appended.
        # "EXPLAIN_CONTEXT_REQUIRED" should appear once.
        self.assertTrue("EXPLAIN_CONTEXT_REQUIRED" in explained.reason_codes)
        expected = tuple(sorted({"PREFINANCING_RULE_UNKNOWN", "EXPLAIN_CONTEXT_REQUIRED"}))
        self.assertEqual(
            tuple(sorted(explained.reason_codes)), expected,
            f"Unplanned reason codes: {explained.reason_codes!r}",
        )
        # With the engine already at COMPLETE the context signal may still be
        # emitted only once; verify it appears alongside any engine reasons.
        self.assertTrue("EXPLAIN_CONTEXT_REQUIRED" in explained.reason_codes)
        self.assertEqual(explained.evaluated_at, evaluated_at)
        # evaluation's honest scenario_id is preserved even without context.
        self.assertEqual(explained.scenario_id, "sports-90")

    def test_hash_is_stable_for_identical_inputs(self):
        evaluation = self.engine.evaluate(BASE_PROJECT, BASE_SCENARIO)
        a = explain(evaluation, BASE_SCENARIO, BASE_PROJECT)
        b = explain(evaluation, BASE_SCENARIO, BASE_PROJECT)
        self.assertEqual(a.to_json(), b.to_json())
        self.assertEqual(a.explainable_hash(), b.explainable_hash())

    def test_different_inputs_yield_different_hash(self):
        evaluation = self.engine.evaluate(BASE_PROJECT, BASE_SCENARIO)
        a = explain(evaluation, BASE_SCENARIO, BASE_PROJECT)
        other = ProjectFinanceInput(
            currency_code="CZK",
            total_project_cost_minor=czk(4_000_000),
            eligible_costs_minor=czk(3_400_000),  # different
            ineligible_costs_minor=czk(400_000),
            nonrecoverable_vat_minor=czk(100_000),
        )
        b = explain(evaluation, BASE_SCENARIO, other)
        self.assertNotEqual(a.explainable_hash(), b.explainable_hash())
        self.assertNotEqual(a.input_snapshot_hash, b.input_snapshot_hash)


if __name__ == "__main__":
    unittest.main()
