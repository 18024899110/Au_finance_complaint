import { expect, test } from "@playwright/test";

const protectedPages = [
  "/cases",
  "/reviews",
  "/knowledge",
  "/admin/official-sources",
  "/audit",
];

test.describe("unauthenticated browser safety", () => {
  for (const path of protectedPages) {
    test(`${path} redirects to login without a local session`, async ({ page }) => {
      const consoleErrors: string[] = [];
      page.on("console", (message) => {
        // The session probe is intentionally rejected before redirecting to login.
        if (message.type() === "error" && !message.text().includes("status of 401")) {
          consoleErrors.push(message.text());
        }
      });

      await page.goto(path);
      await expect(page).toHaveURL(/\/login$/);
      await expect(page.getByRole("heading", { name: "登录" })).toBeVisible();
      expect(consoleErrors).toEqual([]);
    });
  }

  test("protected BFF reads and mutations authenticate before dispatch", async ({ request }) => {
    const read = await request.get("/api/backend/api/v1/cases");
    expect(read.status()).toBe(401);
    expect(await read.json()).toEqual({ detail: "web_session_bridge_not_configured" });

    const mutation = await request.post("/api/backend/api/v1/runs/123e4567-e89b-12d3-a456-426614174000/cancel");
    expect(mutation.status()).toBe(401);
    expect(await mutation.json()).toEqual({ detail: "web_session_bridge_not_configured" });
  });

  test("mobile layout has no horizontal overflow", async ({ page }) => {
    await page.goto("/cases");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { name: "登录" })).toBeVisible();
    const dimensions = await page.evaluate(() => ({
      clientWidth: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth,
    }));
    expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.clientWidth);
  });
});
