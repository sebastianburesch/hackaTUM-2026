/** B5 smoke test (Abschnitt 21): project list → overview → top finding opens the drawer with code and facts.
 * Runs against MSW fixtures (`npm run dev:mock`) or, with BASE_URL, against the real stack. */
import { expect, test } from "@playwright/test";

test("skeleton report is navigable end to end", async ({ page }) => {
  await page.goto("/");
  // First project in the list (MSW: "Shop (layered-java)"; real stack: whatever was analysed first).
  await page.locator("main a[href^='/projects/']:not([href='/projects/new'])").first().click();
  await expect(page.getByText("Zuerst beheben")).toBeVisible();
  await expect(page.getByText("Stub-Daten")).toBeVisible();

  const firstFinding = page.locator("section", { hasText: "Zuerst beheben" }).getByRole("button").first();
  await firstFinding.click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Fakten")).toBeVisible();
  await expect(page).toHaveURL(/finding=/);
  await page.keyboard.press("Escape");
  await expect(page).not.toHaveURL(/finding=/);
});

test("theme toggle switches data-theme", async ({ page }) => {
  await page.goto("/");
  const before = await page.evaluate(() => document.documentElement.dataset.theme);
  await page.getByRole("button", { name: /Darstellung/ }).click();
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).not.toBe(before);
});

test("placeholder pages render for modules not built yet", async ({ page }) => {
  await page.goto("/");
  await page.locator("main a[href^='/projects/']:not([href='/projects/new'])").first().click();
  await expect(page.getByText("Zuerst beheben")).toBeVisible();
  await page.getByRole("navigation", { name: "Analyse" }).getByRole("link", { name: /Hotspots/ }).click();
  await expect(page.getByText("Wird gebaut")).toBeVisible();
});
