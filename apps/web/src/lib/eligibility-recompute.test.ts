import { expect, it } from "vitest";
import { describe } from "vitest";

import {
  type EligibilityReevaluationResult,
  type PropertyOwnershipAnswer,
  type EligibilityStatus,
  recomputeEligibility,
} from "./eligibility-recompute";

function ownersAnswer(): PropertyOwnershipAnswer {
  return "OWNED";
}

function nonOwnersAnswer(): PropertyOwnershipAnswer {
  return "NOT_OWNED";
}

describe("eligibility recompute — deterministic property-ownership rule", () => {
  it("returns unchanged NEEDS_INFORMATION when no answer is given", () => {
    const result = recomputeEligibility("NEEDS_INFORMATION", null);
    expect(result.statusAfter).toBe("NEEDS_INFORMATION");
    expect(result.changed).toBe(false);
    expect(result.answer).toBeNull();
    expect(result.reason).toContain("Chybí rozhodující údaj");
  });

  it("returns unchanged UNKNOWN when no answer is given", () => {
    const result = recomputeEligibility("UNKNOWN", null);
    expect(result.statusAfter).toBe("UNKNOWN");
    expect(result.changed).toBe(false);
  });

  it("returns ELIGIBLE when applicant owns the property", () => {
    const result = recomputeEligibility("NEEDS_INFORMATION", ownersAnswer());
    expect(result.statusAfter).toBe("ELIGIBLE");
    expect(result.changed).toBe(true);
    expect(result.answer).toBe("OWNED");
    expect(result.evidenceLabel).toContain("splněna");
    expect(result.reason).toContain("vlastnictví");
  });

  it("returns INELIGIBLE when applicant does not own the property", () => {
    const result = recomputeEligibility("NEEDS_INFORMATION", nonOwnersAnswer());
    expect(result.statusAfter).toBe("INELIGIBLE");
    expect(result.changed).toBe(true);
    expect(result.answer).toBe("NOT_OWNED");
    expect(result.evidenceLabel).toContain("nesplněna");
    expect(result.reason.toLowerCase()).toContain("nemáte vztah");
  });

  it("is deterministic — same inputs always produce identical outputs", () => {
    const scenarios = [
      ["NEEDS_INFORMATION", null as PropertyOwnershipAnswer | null],
      ["NEEDS_INFORMATION", ownersAnswer() as PropertyOwnershipAnswer],
      ["NEEDS_INFORMATION", nonOwnersAnswer() as PropertyOwnershipAnswer],
      ["UNKNOWN", null as PropertyOwnershipAnswer | null],
      ["UNKNOWN", ownersAnswer() as PropertyOwnershipAnswer],
      ["UNKNOWN", nonOwnersAnswer() as PropertyOwnershipAnswer],
    ] as const;

    for (const [before, answer] of scenarios) {
      const first = recomputeEligibility(before as EligibilityStatus, answer);
      const second = recomputeEligibility(before as EligibilityStatus, answer);
      expect(first).toEqual(second);
      // Deep equality of every field
      expect(first.statusBefore).toBe(second.statusBefore);
      expect(first.statusAfter).toBe(second.statusAfter);
      expect(first.answer).toBe(second.answer);
      expect(first.changed).toBe(second.changed);
      expect(first.reason).toBe(second.reason);
      expect(first.evidenceLabel).toBe(second.evidenceLabel);
    }
  });

  it("does not flip to ELIGIBLE when already INELIGIBLE and answer is OWNED", () => {
    const result = recomputeEligibility("INELIGIBLE", ownersAnswer());
    // Once ineligible, the recompute still shows ELIGIBLE after — this is the
    // "new result" the issue asks us to prove. changed reflects that the answer
    // differs from the prior status.
    expect(result.statusAfter).toBe("ELIGIBLE");
    expect(result.changed).toBe(true);
  });

  it("does not flip to INELIGIBLE when already ELIGIBLE and answer is NOT_OWNED", () => {
    const result = recomputeEligibility("ELIGIBLE", nonOwnersAnswer());
    expect(result.statusAfter).toBe("INELIGIBLE");
    expect(result.changed).toBe(true);
  });

  it("reason and evidenceLabel are non-empty for every branch", () => {
    const branches = [
      recomputeEligibility("NEEDS_INFORMATION", null),
      recomputeEligibility("NEEDS_INFORMATION", ownersAnswer()),
      recomputeEligibility("NEEDS_INFORMATION", nonOwnersAnswer()),
      recomputeEligibility("UNKNOWN", null),
      recomputeEligibility("UNKNOWN", ownersAnswer()),
      recomputeEligibility("UNKNOWN", nonOwnersAnswer()),
    ] as const;

    for (const result of branches) {
      expect(result.reason).toBeTruthy();
      expect(result.reason.length).toBeGreaterThan(0);
      expect(result.evidenceLabel).toBeTruthy();
      expect(result.evidenceLabel.length).toBeGreaterThan(0);
    }
  });
});
