/**
 * Deterministic eligibility recompute for the property-ownership progressive question.
 *
 * Mirrors the Python eligibility evaluator (packages/eligibility/src/.../evaluator.py)
 * behavior for the single scenario: grant requires proof of property ownership, applicant
 * has not yet answered. NEEDS_INFORMATION → ELIGIBLE | INELIGIBLE once the answer is known.
 *
 * Pure function. Same input → same output. No AI, no probabilistic scoring, no side effects.
 */

export type PropertyOwnershipAnswer = "OWNED" | "NOT_OWNED";
export type EligibilityStatus = "NEEDS_INFORMATION" | "UNKNOWN" | "ELIGIBLE" | "INELIGIBLE";

export interface EligibilityReevaluationResult {
  readonly statusBefore: EligibilityStatus;
  readonly statusAfter: EligibilityStatus;
  readonly answer: PropertyOwnershipAnswer | null;
  readonly changed: boolean;
  readonly reason: string;
  readonly evidenceLabel: string;
}

/**
 * Recompute eligibility after a progressive question about property ownership is answered.
 *
 * @param statusBefore - eligibility status before the answer (NEEDS_INFORMATION or UNKNOWN)
 * @param answer - the user's answer about property ownership, or null if not yet answered
 * @returns deterministic reevaluation result with evidence
 */
export function recomputeEligibility(
  statusBefore: EligibilityStatus,
  answer: PropertyOwnershipAnswer | null,
): EligibilityReevaluationResult {
  if (answer === null) {
    return {
      statusBefore,
      statusAfter: statusBefore,
      answer: null,
      changed: false,
      reason:
        "Chybí rozhodující údaj — bez odpovědi nemůžeme rozhodnout. Neznámý údaj nepovažujeme za splněný ani za nesplněný.",
      evidenceLabel: "Doporučujeme doplnit údaj",
    };
  }

  if (answer === "OWNED") {
    return {
      statusBefore,
      statusAfter: "ELIGIBLE",
      answer: "OWNED",
      changed: statusBefore !== "ELIGIBLE",
      reason:
        "Potvrdil(a) jste vlastnictví nemovitosti, na kterou se projekt vztahuje. Podmínka je splněna.",
      evidenceLabel: "Podmínka vztahu k nemovitosti splněna",
    };
  }

  // NOT_OWNED
  return {
    statusBefore,
    statusAfter: "INELIGIBLE",
    answer: "NOT_OWNED",
    changed: statusBefore !== "INELIGIBLE",
    reason:
      "Nemáte vztah k nemovitosti, na kterou se projekt vztahuje. Podmínka není splněna.",
    evidenceLabel: "Podmínka vztahu k nemovitosti nesplněna",
  };
}
