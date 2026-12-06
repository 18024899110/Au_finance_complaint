import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const protectedPages = [
  "/cases",
  "/reviews",
  "/knowledge",
  "/admin/official-sources",
  "/audit",
];

test.describe("unauthenticated accessibility safety", () => {
  for (const path of protectedPages) {
    test(`${path} has no automatically detectable WCAG violations on login redirect`, async ({ page }) => {
      await page.goto(path);
      await expect(page).toHaveURL(/\/login$/);
      await expect(page.getByRole("heading", { name: "登录" })).toBeVisible();

      const results = await new AxeBuilder({ page })
        .disableRules(["color-contrast"])
        .analyze();
      expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
    });
  }
});
