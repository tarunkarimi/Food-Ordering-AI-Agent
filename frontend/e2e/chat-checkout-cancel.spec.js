import { expect, test } from "@playwright/test";

test("failed chat checkout cancellation keeps checkout state visible", async ({ page }) => {
  const user = { id: 991242, email: "checkout-cancel@example.test", phone: null };
  let cancelRequests = 0;

  await page.addInitScript((authenticatedUser) => {
    localStorage.setItem("food_agent_access_token", "checkout-cancel-token");
    localStorage.setItem("food_agent_user", JSON.stringify(authenticatedUser));
  }, user);

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/auth/me" && request.method() === "GET") {
      await route.fulfill({ json: user });
      return;
    }
    if (path === "/menu-api/" && request.method() === "GET") {
      await route.fulfill({
        json: { restaurant_name: "Test Restaurant", subdomain: "test", items: [] },
      });
      return;
    }
    if (path === "/api/chats/state" && request.method() === "GET") {
      await route.fulfill({
        json: {
          cart: { items: [] },
          values: {
            delivery_address_collection_pending: true,
            delivery_address_missing_fields: ["recipient_name"],
            delivery_address_draft: {},
          },
        },
      });
      return;
    }
    if (path === "/api/chats/checkout/cancel" && request.method() === "POST") {
      cancelRequests += 1;
      await route.fulfill({ status: 503, json: { detail: "Temporary failure." } });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      await route.fulfill({ status: 501, json: { detail: "Unexpected test request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    await route.abort();
  });

  await page.goto("/assistant");
  await expect(page.getByRole("heading", { name: "What sounds good?" })).toBeVisible();
  const addressPanel = page.locator(".chat-address-panel");
  await expect(addressPanel).toBeVisible();
  await addressPanel.getByRole("button", { name: "Cancel checkout" }).click();

  await expect(page.getByRole("alert")).toContainText(
    "Checkout could not be cancelled. Your secure checkout is still active",
  );
  await expect(addressPanel).toBeVisible();
  expect(cancelRequests).toBe(1);
});
