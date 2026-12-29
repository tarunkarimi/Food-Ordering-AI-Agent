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
      await route.fulfill({
        json: {
          available_points: 0,
          lifetime_earned_points: 0,
          lifetime_redeemed_points: 0,
          enabled: false,
          earning_configured: false,
          redemption_configured: false,
          transactions: [],
        },
      });
      return;
    }
    if (path === "/api/notifications" && method === "GET") {
      await route.fulfill({ json: { notifications: [], total: 0, unread: 0, limit: 1, offset: 0 } });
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

test("profile blocks empty preference saves and shows inactive loyalty messaging", async ({ page }) => {
  const USER = { id: 990042, email: "foodai-profile-empty@example.test", phone: null };
  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "synthetic-profile-empty-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, USER);

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();

    if (path === "/api/auth/me" && method === "GET") {
      await route.fulfill({ json: USER });
      return;
    }
    if (path === "/menu-api/" && method === "GET") {
      await route.fulfill({ json: { restaurant_name: "Profile Empty Kitchen", subdomain: "test", items: [] } });
      return;
    }
    if (path === "/api/chats/state" && method === "GET") {
      await route.fulfill({ json: { cart: { items: [] } } });
      return;
    }
    if (path === "/api/notifications" && method === "GET") {
      await route.fulfill({ json: { notifications: [], total: 0, unread: 0, limit: 1, offset: 0 } });
      return;
    }
    if (path === "/api/offers/loyalty" && method === "GET") {
      await route.fulfill({
        json: {
          available_points: 0,
          enabled: false,
          earning_configured: false,
          redemption_configured: false,
          transactions: [],
        },
      });
      return;
    }
    if (path === "/api/preferences" && method === "GET") {
      await route.fulfill({ json: { preferences: null } });
      return;
    }
    if (path === "/api/preferences" && method === "PATCH") {
      await route.fulfill({ status: 500, json: { detail: "Should not save empty preferences." } });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      await route.fulfill({ status: 501, json: { detail: "Unexpected empty-profile request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    await route.abort("blockedbyclient");
  });

  await page.goto("/profile");
  await expect(page.getByText(/You have not saved any food preferences yet/)).toBeVisible();
  await expect(page.getByText(/Rewards are not active yet/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Your loyalty points" }).getByRole("strong")).toHaveText("0");
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByRole("alert")).toContainText("Enter at least one preference before saving.");
});
