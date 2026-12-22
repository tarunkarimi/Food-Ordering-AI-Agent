import { expect, test } from "@playwright/test";

const USER = { id: 991240, email: "restaurant-cart@example.test", phone: null };
const RESTAURANTS = [
  { name: "Restaurant Alpha", subdomain: "alpha", city: "Hyderabad", cuisine_types: ["South Indian"], item_count: 1 },
  { name: "Restaurant Beta", subdomain: "beta", city: "Hyderabad", cuisine_types: ["North Indian"], item_count: 1 },
];
const MENUS = {
  alpha: [{ id: "alpha-item", title: "Alpha Dosa", description: "Alpha menu item", category: "Breakfast", is_vegetarian: true, base_price: 9 }],
  beta: [{ id: "beta-item", title: "Beta Thali", description: "Beta menu item", category: "Meals", is_vegetarian: true, base_price: 14 }],
};

test("cart and checkout keep the selected restaurant through refresh and restaurant changes", async ({ page }) => {
  const carts = new Map([ ["alpha", new Map()], ["beta", new Map()], ["test", new Map()] ]);
  const cartRequests = [];
  const stateRequests = [];
  const checkoutRequests = [];
  const unexpected = [];

  await page.addInitScript(({ user }) => {
    localStorage.setItem("food_agent_access_token", "restaurant-cart-test-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { user: USER });

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();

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
    if (path === "/api/restaurants/favorites" && method === "GET") {
      await route.fulfill({ json: { favorites: [] } });
      return;
    }
    if (path.startsWith("/api/restaurants/favorites/")) {
      const subdomain = path.split("/").at(-1);
      if (method === "PUT") {
        await route.fulfill({ json: { favorite: { subdomain, name: `Restaurant ${subdomain.toUpperCase()}` } } });
      } else {
        await route.fulfill({ status: 204, body: "" });
      }
      return;
    }
    if (/^\/api\/restaurants\/[^/]+\/reviews$/.test(path) && method === "GET") {
      await route.fulfill({ json: { reviews: [], total: 0, average_rating: null, eligible_orders: [] } });
      return;
    }
    if (path === "/menu-api/restaurants" && method === "GET") {
      await route.fulfill({
        json: {
          restaurants: RESTAURANTS,
          total: RESTAURANTS.length,
          offset: Number(url.searchParams.get("offset") || 0),
          limit: Number(url.searchParams.get("limit") || 12),
          facets: { cities: [{ name: "Hyderabad", count: 2 }], cuisines: [], localities: [] },
        },
      });
      return;
    }
    if (path.startsWith("/menu-api/restaurants/") && method === "GET") {
      const subdomain = path.split("/").at(-1);
      const restaurant = RESTAURANTS.find((entry) => entry.subdomain === subdomain);
      await route.fulfill({
        json: { ...restaurant, restaurant_name: restaurant.name, items: MENUS[subdomain] },
      });
      return;
    }
    if (path === "/menu-api/" && method === "GET") {
      const subdomain = url.searchParams.get("subdomain") || "test";
      await route.fulfill({
        json: {
          restaurant_name: subdomain === "test" ? "Test Restaurant" : RESTAURANTS.find((entry) => entry.subdomain === subdomain)?.name,
          subdomain,
          items: MENUS[subdomain] || [],
        },
      });
      return;
    }
    if (path === "/api/chats/state" && method === "GET") {
      const subdomain = url.searchParams.get("subdomain");
      stateRequests.push({ subdomain, restaurantName: url.searchParams.get("restaurant_name") });
      const items = [...(carts.get(subdomain)?.values() || [])].map((item) => ({
        item_id: item.item_id,
        title: item.title,
        units: [{ key: `${item.item_id}|no_variant`, quantity: item.quantity, base_price: item.base_price }],
      }));
      await route.fulfill({ json: { cart: { items } } });
      return;
    }
    if (path.startsWith("/api/chats/cart/") && method === "POST") {
      const endpoint = path.split("/").at(-1);
      const body = request.postDataJSON();
      cartRequests.push({ endpoint, ...body });
      const cart = carts.get(body.subdomain);
      if (!cart) {
        await route.fulfill({ status: 422, json: { detail: "Unknown test restaurant" } });
        return;
      }
      if (endpoint === "add") {
        const menuItem = MENUS[body.subdomain].find((item) => item.id === body.item_id);
        const existing = cart.get(body.item_id);
        cart.set(body.item_id, {
          item_id: body.item_id,
          title: menuItem.title,
          quantity: (existing?.quantity || 0) + body.quantity,
          base_price: menuItem.base_price,
        });
      } else if (endpoint === "remove") {
        const existing = cart.get(body.item_id);
        if (existing && existing.quantity > body.quantity) cart.set(body.item_id, { ...existing, quantity: existing.quantity - body.quantity });
        else cart.delete(body.item_id);
      } else if (endpoint === "clear") {
        cart.clear();
      }
      await route.fulfill({ json: { success: true } });
      return;
    }
    if (path === "/api/cart/checkout" && method === "POST") {
      checkoutRequests.push({ idempotencyKey: request.headers()["idempotency-key"] });
      const alphaCart = carts.get("alpha");
      expect([...alphaCart.values()].map((item) => item.item_id)).toEqual(["alpha-item"]);
      alphaCart.clear();
      await route.fulfill({
        json: { success: true, order_id: "alpha-order-001", status: "confirmed", subtotal: 9 },
      });
      return;
    }
    if (path.startsWith("/api/orders/") && method === "GET") {
      await route.fulfill({ json: { order_id: "alpha-order-001", status: "confirmed", subtotal: 9, items: [] } });
      return;
    }
    if (path === "/api/operations/orders/alpha-order-001/substitutions" && method === "GET") {
      await route.fulfill({ json: { items: [] } });
      return;
    }
    if (path === "/api/operations/orders/alpha-order-001/delivery-tracking" && method === "GET") {
      await route.fulfill({ json: { order_id: "alpha-order-001", status: "confirmed", delivery_partner: null, location: null, history: [] } });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      unexpected.push(`${method} ${path}`);
      await route.fulfill({ status: 501, json: { detail: "Unexpected API request in isolated test." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    unexpected.push(`${method} ${url.origin}${path}`);
    await route.abort();
  });

  await page.goto("/restaurants");
  await page.getByRole("article").filter({ hasText: "Restaurant Alpha" }).getByRole("button", { name: "View restaurant" }).click();
  await expect(page.locator('[data-restaurant-subdomain="alpha"]')).toBeVisible();
  const alphaCard = page.locator(".food-card").filter({ hasText: "Alpha Dosa" });
  await alphaCard.scrollIntoViewIfNeeded();
  await alphaCard.getByRole("button", { name: "Add" }).click();
  await page.getByRole("link", { name: /Cart/ }).click();
  await expect(page.locator(".cart-page-item").filter({ hasText: "Alpha Dosa" })).toBeVisible();

  await page.reload();
  await expect(page.locator(".cart-page-item").filter({ hasText: "Alpha Dosa" })).toBeVisible();
  const alphaLine = page.locator(".cart-page-item").filter({ hasText: "Alpha Dosa" });
  await alphaLine.getByRole("button", { name: "Increase quantity of Alpha Dosa" }).click();
  await expect(alphaLine.locator(".cart-quantity-value")).toHaveText("2");
  await alphaLine.getByRole("button", { name: "Decrease quantity of Alpha Dosa" }).click();
  await expect(alphaLine.locator(".cart-quantity-value")).toHaveText("1");
  await page.getByRole("button", { name: "Continue to checkout" }).click();
  await page.getByLabel("Recipient name").fill("Synthetic Restaurant Recipient");
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByLabel("House / building").fill("2 Test House");
  await page.getByLabel("Street / locality").fill("Test Road");
  await page.getByLabel("City").fill("Hyderabad");
  await page.getByLabel("State").fill("Telangana");
  await page.getByLabel("PIN code").fill("500001");
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByText("alpha-order-001", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Restaurants" }).click();
  await page.getByRole("article").filter({ hasText: "Restaurant Beta" }).getByRole("button", { name: "View restaurant" }).click();
  await expect(page.locator('[data-restaurant-subdomain="beta"]')).toBeVisible();
  const betaCard = page.locator(".food-card").filter({ hasText: "Beta Thali" });
  await betaCard.scrollIntoViewIfNeeded();
  await betaCard.getByRole("button", { name: "Add" }).click();
  await page.getByRole("link", { name: /Cart/ }).click();
  const betaLine = page.locator(".cart-page-item").filter({ hasText: "Beta Thali" });
  await expect(betaLine).toBeVisible();
  await page.getByRole("button", { name: "Clear cart" }).click();
  await expect(page.getByText("Your cart is empty", { exact: true })).toBeVisible();

  expect(cartRequests.map(({ endpoint, restaurant_name, subdomain }) => ({ endpoint, restaurant_name, subdomain }))).toEqual([
    { endpoint: "add", restaurant_name: "Restaurant Alpha", subdomain: "alpha" },
    { endpoint: "add", restaurant_name: "Restaurant Alpha", subdomain: "alpha" },
    { endpoint: "remove", restaurant_name: "Restaurant Alpha", subdomain: "alpha" },
    { endpoint: "add", restaurant_name: "Restaurant Beta", subdomain: "beta" },
    { endpoint: "clear", restaurant_name: "Restaurant Beta", subdomain: "beta" },
  ]);
  expect(stateRequests.some((request) => request.subdomain === "alpha" && request.restaurantName === "Restaurant Alpha")).toBe(true);
  expect(stateRequests.some((request) => request.subdomain === "beta" && request.restaurantName === "Restaurant Beta")).toBe(true);
  expect(checkoutRequests).toHaveLength(1);
  expect(checkoutRequests[0].idempotencyKey).toBeTruthy();
  expect(unexpected).toEqual([]);
});
