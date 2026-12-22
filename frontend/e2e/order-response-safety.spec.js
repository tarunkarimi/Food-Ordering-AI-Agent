import { expect, test } from "@playwright/test";

const USER = { id: 992204, email: "order-safety@example.test", phone: null };
const TOKEN = "synthetic-order-safety-token";
const ITEM = {
  id: "order-safety-item",
  title: "Order Safety Biryani",
  description: "Synthetic item used for order response validation.",
  category: "Biryani",
  base_price: 12,
  variations: [],
};
const ORDER_ID = "SYNTHETIC-CONFIRMED-ORDER-007";

async function installSession(page) {
  const requests = [];
  await page.addInitScript(({ user, token }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
    localStorage.setItem("food_agent_session", "order-safety-session");
  }, { user: USER, token: TOKEN });

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    if (path.startsWith("/api/")) requests.push(`${method} ${path}`);

    if (path === "/api/auth/me" && method === "GET") {
      await route.fulfill({ json: USER });
      return;
    }
    if (path === "/api/offers" && method === "GET") {
      await route.fulfill({ json: { offers: [] } });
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
    if (path === "/menu-api/" && method === "GET") {
      await route.fulfill({ json: { restaurant_name: "Order Safety Kitchen", subdomain: "test", items: [ITEM] } });
      return;
    }
    if (path === "/api/chats/state" && method === "GET") {
      await route.fulfill({
        json: {
          cart: {
            items: [{
              item_id: ITEM.id,
              title: ITEM.title,
              units: [{ key: `${ITEM.id}|no_variant`, quantity: 2, base_price: 12, variation: null }],
            }],
          },
        },
      });
      return;
    }
    if (path === `/api/orders/${ORDER_ID}` && method === "GET") {
      await route.fulfill({
        json: {
          order_id: ORDER_ID,
          restaurant_name: "Order Safety Kitchen",
          subdomain: "test",
          status: "confirmed",
          subtotal: 24,
          created_at: "2026-11-24T12:00:00Z",
          items: [{ item_id: ITEM.id, title: ITEM.title, quantity: 2, base_price: 12 }],
        },
      });
      return;
    }
    if (path === "/api/cart/checkout" && method === "POST") {
      expect(request.headers().authorization).toBe(`Bearer ${TOKEN}`);
      await route.fulfill({
        status: 200,
        json: { success: true, order_id: "   ", status: "pending", subtotal: 24 },
      });
      return;
    }
    if (path === `/api/cart/orders/${ORDER_ID}` && method === "DELETE") {
      expect(request.headers().authorization).toBe(`Bearer ${TOKEN}`);
      await route.fulfill({
        status: 200,
        json: { success: true, order_id: "A-DIFFERENT-ORDER", status: "cancelled" },
      });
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
    await route.abort("blockedbyclient");
  });
  return requests;
}

test("checkout rejects a successful HTTP response without confirmed order evidence", async ({ page }) => {
  const requests = await installSession(page);
  await page.goto("/checkout");
  await expect(page.getByRole("heading", { name: "Review your order" })).toBeVisible();
  await expect(page.getByText(ITEM.title, { exact: false }).first()).toBeVisible();
  await page.getByLabel("Recipient name").fill("Synthetic Recipient");
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByLabel("House / building").fill("12 Test House");
  await page.getByLabel("Street / locality").fill("Test Road");
  await page.getByLabel("City").fill("Hyderabad");
  await page.getByLabel("State").fill("Telangana");
  await page.getByLabel("PIN code").fill("500001");

  await page.getByRole("button", { name: "Place order" }).click();

  await expect(page.locator(".page-error")).toContainText("did not confirm this order");
  await expect(page).toHaveURL(/\/checkout$/);
  await expect(page.getByText(ITEM.title, { exact: false }).first()).toBeVisible();
  await expect(page.getByText("Thank you for your order.")).toHaveCount(0);
  const intents = await page.evaluate(() => Object.keys(sessionStorage).filter((key) => key.startsWith("food_agent_checkout_intent:")));
  expect(intents).toHaveLength(1);
  expect(requests).toContain("POST /api/cart/checkout");
});

test("cancellation rejects a mismatched order response and leaves displayed status unchanged", async ({ page }) => {
  const requests = await installSession(page);
  await page.goto(`/orders/${ORDER_ID}`);
  await expect(page.getByRole("heading", { name: "Thank you for your order." })).toBeVisible();

  await page.getByRole("button", { name: "Cancel order" }).click();

  await expect(page.locator(".page-error").filter({ hasText: "did not confirm cancellation" })).toBeVisible();
  await expect(page.getByText("confirmed", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "This order was cancelled." })).toHaveCount(0);
  expect(requests).toContain(`DELETE /api/cart/orders/${ORDER_ID}`);
});
