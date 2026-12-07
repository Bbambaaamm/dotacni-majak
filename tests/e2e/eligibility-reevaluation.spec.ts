import { expect, test } from "@playwright/test";

test("eligibility reevaluation — UNKNOWN ownership → progressive question → deterministic result", async ({ page }) => {
  // 1. Navigate to the demo page
  await page.goto("/eligibility-reevaluation");

  // 2. Verify the UNKNOWN / NEEDS_INFORMATION state is shown with the progressive question
  await expect(page.getByRole("heading", { name: /Potřebujeme ověřit vztah k nemovitosti/ })).toBeVisible();
  await expect(
    page.getByText(/Některé dotační výzvy podmíněné jsou vztahem k nemovitosti/),
  ).toBeVisible();

  // 3. Verify both answer options are present
  await expect(page.getByRole("button", { name: /Ano, vlastním nemovitost/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Ne, nemám vztah k nemovitosti/ })).toBeVisible();

  // 4. Click "No, I don't have a relationship to the property" → INELIGIBLE
  await page.getByRole("button", { name: /Ne, nemám vztah k nemovitosti/ }).click();

  // 5. Verify the deterministic INELIGIBLE result appears with evidence
  await expect(
    page.getByRole("heading", { name: /Podmínka nesplněna — výzva není způsobilá z tohoto důvodu/ }),
  ).toBeVisible();
  await expect(page.getByText(/Nemáte vztah k nemovitosti/)).toBeVisible();
  await expect(page.getByText(/Podmínka vztahu k nemovitosti nesplněna/)).toBeVisible();
  await expect(page.getByText(/Stejná odpověď vždy vede k stejnému výsledku/)).toBeVisible();
  await expect(page.getByText(/Bez AI, bez odhadů/)).toBeVisible();
  await expect(page.getByText(/Zhodnotilo se z „NEEDS_INFORMATION"/)).toBeVisible();
  await expect(page.getByText(/na „INELIGIBLE"/)).toBeVisible();

  // 6. Verify no stale cache — the old UNKNOWN state text is no longer the primary heading
  await expect(page.getByRole("heading", { name: /Potřebujeme ověřit vztah k nemovitosti/ })).not.toBeVisible();

  // 7. Reset and verify we can go back to the question
  await page.getByRole("button", { name: /Zpět k otázce/ }).click();
  await expect(page.getByRole("button", { name: /Ano, vlastním nemovitost/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Ne, nemám vztah k nemovitosti/ })).toBeVisible();

  // 8. Click "Yes, I own the property" → ELIGIBLE
  await page.getByRole("button", { name: /Ano, vlastním nemovitost/ }).click();

  // 9. Verify the deterministic ELIGIBLE result
  await expect(
    page.getByRole("heading", { name: /Podmínka splněna — výzva může být způsobilá/ }),
  ).toBeVisible();
  await expect(page.getByText(/vlastnictví nemovitosti, na kterou se projekt vztahuje/)).toBeVisible();
  await expect(page.getByText(/Podmínka vztahu k nemovitosti splněna/)).toBeVisible();
  await expect(page.getByText(/Zhodnotilo se z „NEEDS_INFORMATION"/)).toBeVisible();
  await expect(page.getByText(/na „ELIGIBLE"/)).toBeVisible();

  // 10. Verify determinism: clicking the same answer again produces the same result
  await page.getByRole("button", { name: /Zpět k otázce/ }).click();
  await page.getByRole("button", { name: /Ano, vlastním nemovitost/ }).click();
  await expect(
    page.getByRole("heading", { name: /Podmínka splněna — výzva může být způsobilá/ }),
  ).toBeVisible();

  // 11. Navigate to /jak-to-funguje and verify the why-we-ask page is real (not placeholder)
  await page.goto("/jak-to-funguje");
  await expect(page.getByRole("heading", { name: /Proč se ptáme na jedny údaje a neusuzujeme zdaleka/ })).toBeVisible();
  await expect(page.getByText(/Některé dotační výzvy podmíněné jsou vztahem k nemovitosti/)).toBeVisible();
  await expect(page.getByText(/bez AI, bez odhadů/)).toBeVisible();
  await expect(page.getByText(/sessionStorage/)).toBeVisible();
  // The old PlaceholderPage text must not appear
  await expect(page.getByText(/Tato část je připravená pro navazující implementační issue/)).not.toBeVisible();
});

test("eligibility reevaluation — no fake result when no answer is given", async ({ page }) => {
  await page.goto("/eligibility-reevaluation");

  // The page should show the question and answer buttons but NO result yet
  await expect(page.getByRole("heading", { name: /Potřebujeme ověřit vztah k nemovitosti/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Ano, vlastním nemovitost/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Ne, nemám vztah k nemovitosti/ })).toBeVisible();

  // There should be no result article visible before answering
  await expect(page.getByRole("article", { name: /demo ověření způsobilosti/ })).not.toBeVisible();
  // Also verify no ELIGIBLE/INELIGIBLE heading appears
  await expect(page.getByRole("heading", { name: /Podmínka splněna/ })).not.toBeVisible();
  await expect(page.getByRole("heading", { name: /Podmínka nesplněna/ })).not.toBeVisible();
});
