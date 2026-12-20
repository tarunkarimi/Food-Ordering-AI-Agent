import { expect, test } from "@playwright/test";

const USER = { id: 990041, email: "foodai-profile@example.test", phone: null };

test("profile shows saved preferences from the API and keeps edits after refresh", async ({ page }) => {
  const persistence = { preferences: null, getCount: 0, requests: [], unexpected: [] };
  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "synthetic-profile-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, USER);

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();

    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) persistence.requests.push(`${method} ${path}`);
    if (path === "/api/auth/me" && method === "GET") {
      await route.fulfill({ json: USER });
      return;
    }
    if (path === "/menu-api/" && method === "GET") {
      expect(url.searchParams.get("subdomain")).toBe("test");
      await route.fulfill({ json: { restaurant_name: "Profile Test Kitchen", subdomain: "test", items: [] } });
      return;
    }
    if (path === "/api/chats/state" && method === "GET") {
      await route.fulfill({ json: { cart: { items: [] } } });
      return;
    }
    if (path === "/api/loyalty" && method === "GET") {
      await route.fulfill({ json: { points_balance: 0, lifetime_points: 0, transactions: [] } });
      return;
    }
    if (path === "/api/offers/loyalty" && method === "GET") {
      await route.fulfill({ json: { available_points: 0, lifetime_points: 0, transactions: [] } });
      return;
    }
    if (path === "/api/preferences" && method === "GET") {
      persistence.getCount += 1;
      if (persistence.getCount <= 2) {
        await route.fulfill({ status: 503, json: { detail: "Synthetic preference load failure." } });
        return;
      }
      await route.fulfill({ json: { preferences: persistence.preferences } });
      return;
    }
    if (path === "/api/preferences" && method === "PATCH") {
      persistence.preferences = { ...(persistence.preferences || {}), ...request.postDataJSON() };
      await route.fulfill({ json: { preferences: persistence.preferences } });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      persistence.unexpected.push(`${method} ${path}`);
      await route.fulfill({ status: 501, json: { detail: "Unexpected profile test request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    persistence.unexpected.push(`${method} ${url.origin}${path}`);
    await route.abort("blockedbyclient");
  });

  await page.goto("/profile");
  const preferencesRegion = page.getByRole("region", { name: "Your saved food preferences" });
  await expect(preferencesRegion.getByRole("alert")).toContainText("Saved preferences are unavailable");
  await preferencesRegion.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText(/You have not saved any food preferences yet/)).toBeVisible();

  await page.getByLabel("Cuisine preference").fill("South Indian");
  await page.getByLabel("Spice level").fill("medium");
  await page.getByLabel("Dietary preference").fill("vegetarian");
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByRole("status").filter({ hasText: "saved to your account" })).toBeVisible();
  await expect(page.locator(".saved-preference-row")).toHaveCount(3);
  await expect(page.locator(".saved-preference-row").filter({ hasText: "Cuisine preference" })).toContainText("South Indian");

  await page.reload();
  await expect(page.locator(".saved-preference-row")).toHaveCount(3);
  await expect(page.locator(".saved-preference-row").filter({ hasText: "Spice level" })).toContainText("medium");
  await expect(page.locator(".saved-preference-row").filter({ hasText: "Dietary preference" })).toContainText("vegetarian");
  expect(persistence.preferences).toEqual({ cuisine_preference: "South Indian", spice_level: "medium", dietary_preference: "vegetarian" });
  expect(persistence.getCount).toBeGreaterThanOrEqual(4);
  expect(persistence.unexpected).toEqual([]);
});
