import { test, expect } from "@playwright/test";

test("reorder validates current menu prices and opens the cart for review", async ({
  page,
}) => {
  const unexpectedRequests = [];
  const orderId = "TEST-REORDER-001";

  await page.addInitScript(() => {
    localStorage.setItem("food_agent_access_token", "test-token");
    localStorage.setItem(
      "food_agent_user",
      JSON.stringify({ id: 1, email: "test@example.com" })
    );
    localStorage.setItem("food_agent_session", "reorder-e2e-session");
  });

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/") || url.origin !== "http://127.0.0.1:5173") {
      unexpectedRequests.push(`${request.method()} ${url.origin}${url.pathname}`);
      await route.abort();
      return;
    }
    await route.continue();
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: 1,
        email: "test@example.com",
      }),
    });
  });

  await page.route("**/api/orders*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());

    if (
      request.method() === "POST" &&
      url.pathname === `/api/orders/${orderId}/reorder`
    ) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          order_id: orderId,
          restaurant_name: "Test Restaurant",
          subdomain: "test",
          status: "confirmed",
          items: [
            {
              item_key: "chicken-biryani|regular",
              item_id: "chicken-biryani",
              title: "Chicken Biryani",
              quantity: 2,
              unit_price: 12.5,
              variation_id: "regular",
              variation_name: "Regular",
              variation_price: 12.5,
              base_price: 12.5,
              variation: { id: "regular", name: "Regular", price: 12.5 },
            },
          ],
          cart: {
            id: 91,
            restaurant_name: "Test Restaurant",
            subdomain: "test",
            total: 25,
            items: [
              {
                id: 1,
                item_key: "chicken-biryani|regular",
                item_id: "chicken-biryani",
                title: "Chicken Biryani",
                quantity: 2,
                unit_price: 12.5,
                variation: { id: "regular", name: "Regular", price: 12.5 },
                line_total: 25,
              },
            ],
          },
        }),
      });
      return;
    }

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        orders: [
          {
            order_id: orderId,
            status: "confirmed",
            restaurant_name: "Test Restaurant",
            subdomain: "test",
            created_at: "2026-09-08T10:00:00Z",
            final_total: 25,
            items: [
              {
                title: "Chicken Biryani",
                quantity: 2,
              },
            ],
          },
        ],
      }),
    });
  });

  await page.route("**/api/chats/state*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        cart: {
          items: [],
        },
      }),
    });
  });

  await page.route("**/menu-api/**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        restaurant_name: "Test Restaurant",
        subdomain: "test",
        items: [
          {
            id: "chicken-biryani",
            title: "Chicken Biryani",
            base_price: 12.5,
            variations: [{ id: "regular", name: "Regular", price: 12.5 }],
          },
        ],
      }),
    });
  });

  await page.goto("/");

  await page.getByRole("link", { name: "My Orders", exact: true }).click();

  await expect(page.getByText(orderId)).toBeVisible();

  await page.getByRole("button", { name: "Reorder", exact: true }).click();

  await expect(page).toHaveURL(/\/cart$/);
  await expect(page.getByText("Chicken Biryani")).toBeVisible();
  await expect(
    page.getByText(/today's menu and prices/i)
  ).toBeVisible();
  expect(
    unexpectedRequests.filter((entry) => entry.includes("/api/chats/orders"))
  ).toEqual([]);
});
