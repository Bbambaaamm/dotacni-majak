import assert from "node:assert/strict";
import { chromium, expect } from "@playwright/test";

// Run against the normal local web/API/catalog started by npm run dev.
// Extra arguments are positive controls chosen from the catalog under test.
const baseURL = "http://localhost:5173";
const controls = process.argv.length > 2 ? process.argv.slice(2) : ["Hledám podporu na biometan"];
const intents = [
  "Spolek chce rekonstruovat tenisové kurty",
  "Obec chce obnovit koupaliště",
  "Škola chce modernizovat vybavení",
  "Firma hledá podporu na energetické úspory",
  "Občan hledá podporu na rekonstrukci bydlení",
];
const browser = await chromium.launch();
try {
  const page = await browser.newPage({ baseURL, locale: "cs-CZ", viewport: { width: 390, height: 844 } });
  for (const [i, intent] of [...intents, ...controls].entries()) {
    const positiveControl = i >= intents.length;
    await page.goto("/");
    const field = page.getByLabel("Co chcete uskutečnit?");
    await field.fill(intent);
    await field.press("Tab");
    const searching = page.waitForResponse(r => r.url().includes("/api/search?"));
    await page.keyboard.press("Enter");
    const response = await searching;
    assert.equal(response.status(), 200);
    const data = await response.json();
    assert.equal(data.intent, intent);
    assert.equal(new URL(page.url()).searchParams.get("intent"), intent);
    await expect(page.getByRole("heading", { name: intent, exact: true })).toBeVisible();
    assert.equal(data.indexState, "READY", "The live catalog must contain searchable calls.");
    if (positiveControl) assert.ok(data.results.length, `Positive control returned no calls: ${intent}`);
    if (!data.results.length) {
      await expect(page.getByText(/Další možnosti podpory mohou existovat i mimo katalog/)).toBeVisible();
      console.log(JSON.stringify({ intent, countOnPage: 0, outcome: "no_match_in_catalog" }));
      continue;
    }
    const first = data.results[0];
    const card = page.locator(".grant-card").first();
    await expect(card).toContainText(first.title);
    await expect(card).toContainText("Proč ji vidíte");
    await card.locator("a[data-result-id]").click();
    await expect(page.locator("main h1")).toHaveText(first.title);
    const action = page.locator("main a.button--primary[href^='https://']").first();
    await expect(action).toBeVisible();
    const officialUrl = await action.getAttribute("href");
    if (positiveControl) {
      const opening = page.waitForEvent("popup");
      await action.click();
      const official = await opening;
      await official.waitForLoadState("domcontentloaded");
      assert.equal(new URL(official.url()).protocol, "https:");
      const navigation = await official.evaluate(() => performance.getEntriesByType("navigation")[0]?.responseStatus);
      assert.ok(navigation >= 200 && navigation < 400, "The official page must be reachable.");
      console.log(JSON.stringify({ officialUrl, finalUrl: official.url(), httpStatus: navigation, title: await official.title() }));
      await official.close();
    }
    await page.getByRole("link", { name: /Zpět na výsledky/ }).click();
    const returned = page.locator("a[data-result-id]").first();
    await expect(returned).toBeFocused();
    assert.equal(await returned.getAttribute("data-result-id"), first.grantCallVersionId);
    console.log(JSON.stringify({ intent, countOnPage: data.results.length, firstTitle: first.title, officialUrl }));
  }
} finally {
  await browser.close();
}
