import { expect, test } from "@playwright/test";

const USER = {
  id: 999009,
  email: "restaurant-operations@example.test",
  phone: null,
  roles: [{ role: "restaurant_partner", restaurant_subdomain: "test" }],
};
const TOKEN = "synthetic-restaurant-operations-token";

test("restaurant role can advance an assigned order through its dashboard", async ({ page }) => {
  const state = {
    status: "confirmed",
    transition: null,
    unexpected: [],
  };

  await page.addInitScript(({ user, token }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { user: USER, token: TOKEN });

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();

    if (path === "/api/auth/me" && method === "GET") {
      await route.fulfill({ json: USER });
    } else if (path === "/menu-api/" && method === "GET") {
      await route.fulfill({
        json: { restaurant_name: "Operations Kitchen", subdomain: "test", items: [] },
      });
    } else if (path === "/api/chats/state" && method === "GET") {
      await route.fulfill({ json: { cart: { items: [] } } });
    } else if (path === "/api/operations/restaurant/orders" && method === "GET") {
      await route.fulfill({
        json: {
          orders: [{
            order_id: "OPS-SYNTHETIC-001",
            restaurant_name: "Operations Kitchen",
            subdomain: "test",
            status: state.status,
            total_items: 2,
            final_total: "20.00",
            created_at: "2026-03-01T10:00:00Z",
          }],
        },
      });
    } else if (path === "/api/operations/restaurant/stats" && method === "GET") {
      await route.fulfill({
        json: { total_orders: 1, by_status: { [state.status]: 1 } },
      });
    } else if (path === "/api/operations/restaurant/report" && method === "GET") {
      await route.fulfill({ json: { business_type: "restaurant", sales: { completed_gross: "20.00" }, financials: { net_earnings: "18.00", commission: "2.00", settlements: [] }, inventory: { total_products: 1, available_products: 1 }, products: [] } });
    } else if (path === "/api/operations/restaurant/orders/OPS-SYNTHETIC-001/substitutions" && method === "GET") {
      await route.fulfill({ json: { items: [] } });
    } else if (path === "/api/operations/restaurant/orders/OPS-SYNTHETIC-001/transition" && method === "POST") {
      state.transition = {
        body: request.postDataJSON(),
        idempotencyKey: request.headers()["idempotency-key"],
      };
      state.status = state.transition.body.status;
      await route.fulfill({ json: { order_id: "OPS-SYNTHETIC-001", status: state.status } });
    } else if (path.startsWith("/api/")) {
      state.unexpected.push(`${method} ${path}`);
      await route.fulfill({ status: 501, json: { detail: "Unexpected isolated request." } });
    } else if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
    } else {
      state.unexpected.push(`${method} ${url.origin}${path}`);
      await route.abort();
    }
  });

  await page.goto("/");
  await page.getByRole("link", { name: "Restaurant ops", exact: true }).click();
  await expect(page).toHaveURL(/\/ops\/restaurant$/);
  await expect(page.getByRole("heading", { name: "Fulfilment dashboard" })).toBeVisible();
  await expect(page.getByText("OPS-SYNTHETIC-001")).toBeVisible();
  await page.getByRole("button", { name: "Start preparing" }).click();

  await expect(page.getByRole("button", { name: "Ready for pickup" })).toBeVisible();
  expect(state.transition).toMatchObject({
    body: { status: "preparing" },
  });
  expect(state.transition.idempotencyKey).toMatch(/^ops:/);
  expect(state.unexpected).toEqual([]);
});
