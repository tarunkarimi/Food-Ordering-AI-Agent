import { test, expect } from "@playwright/test";

const USER = { id: 999103, email: "foodai-routes@example.test", phone: null };
const TOKEN = "synthetic-foodai-route-token";
const MENU = [
  {
    id: "route-dumpling",
    title: "Route Test Dumplings",
    description: "A synthetic dumpling dish for route and cart coverage.",
    category: "Small plates",
    base_price: 8,
    variations: [{ id: "large", name: "Large", price: 12 }],
  },
  { id: "route-salad", title: "Garden Salad", description: "Fresh greens.", category: "Salads", base_price: 7, is_vegetarian: true },
];

test("independent routes share navigation, cart, checkout, orders, preferences, and profile state", async ({ page }) => {
  const state = {
    cart: new Map(),
    orders: [],
    failNextCheckout: false,
    delayNextCheckout: false,
    checkoutKeys: [],
    expectedCheckoutResourceFailures: 0,
    preferences: { cuisine_preference: "South Indian", dietary_preference: "vegetarian" },
    requests: [],
    unexpected: [],
  };
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") {
      const text = message.text();
      if (state.expectedCheckoutResourceFailures > 0 && text.includes("503 (Service Unavailable)")) {
        state.expectedCheckoutResourceFailures -= 1;
        return;
      }
      pageErrors.push(text);
    }
  });

  await page.addInitScript(({ user, token }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { user: USER, token: TOKEN });

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    if (path.startsWith("/api/")) state.requests.push(`${method} ${path}`);

    if (path === "/api/auth/me" && method === "GET") {
      await route.fulfill({ json: USER });
      return;
    }
    if (path === "/api/auth/logout" && method === "POST") {
      await route.fulfill({ json: { success: true } });
      return;
    }
    if (path === "/menu-api/" && method === "GET") {
      expect(url.searchParams.get("subdomain")).toBe("test");
      await route.fulfill({ json: { restaurant_name: "Route Test Kitchen", subdomain: "test", items: MENU } });
      return;
    }
    if (path === "/menu-api/restaurants" && method === "GET") {
      await route.fulfill({ json: { restaurants: [], total: 0, offset: 0, limit: 100, facets: { cities: [], cuisines: [], localities: [] } } });
      return;
    }
    if (path === "/api/chats/state" && method === "GET") {
      await route.fulfill({ json: { cart: { items: [...state.cart.values()].map((item) => ({
        item_id: item.item_id,
        title: item.title,
        units: [{ key: `${item.item_id}|${item.variation_id}`, quantity: item.quantity, base_price: item.base_price, variation: item.variation }],
      })) } } });
      return;
    }
    if ((path === "/api/chats/cart/add" || path === "/api/chats/cart/remove") && method === "POST") {
      const body = request.postDataJSON();
      expect(body.subdomain).toBe("test");
      expect(body.restaurant_name).toBe("Route Test Kitchen");
      const key = `${body.item_id}|${body.variation_id}`;
      const current = state.cart.get(key);
      const item = MENU.find((entry) => entry.id === body.item_id);
      const variation = item?.variations?.find((entry) => entry.id === body.variation_id) || null;
      if (path.endsWith("/add")) {
        state.cart.set(key, {
          item_id: body.item_id,
          title: body.title,
          variation_id: body.variation_id,
          quantity: (current?.quantity || 0) + body.quantity,
          variation,
          base_price: variation?.price ?? item?.base_price,
        });
      } else if (current) {
        const quantity = current.quantity - body.quantity;
        if (quantity > 0) state.cart.set(key, { ...current, quantity });
        else state.cart.delete(key);
      }
      await route.fulfill({ json: { success: true } });
      return;
    }
    if (path === "/api/chats/orders" && method === "POST") {
      await route.fulfill({ status: 200, contentType: "text/event-stream", body: "data: {\"content\":\"I recommend the Route Test Dumplings.\"}\n\ndata: [DONE]\n\n" });
      return;
    }
    if (path === "/api/cart/checkout" && method === "POST") {
      const body = request.postDataJSON();
      expect(body.confirm).toBe(true);
      expect(request.headers()["idempotency-key"]).toBeTruthy();
      state.checkoutKeys.push(request.headers()["idempotency-key"]);
      if (state.failNextCheckout) {
        state.failNextCheckout = false;
        await route.fulfill({ status: 503, json: { detail: "Ordering service unavailable" } });
        return;
      }
      if (state.delayNextCheckout) {
        state.delayNextCheckout = false;
        await new Promise((resolve) => setTimeout(resolve, 200));
      }
      const lines = [...state.cart.values()];
      if (!lines.length) {
        await route.fulfill({ status: 400, json: { detail: "Cart is empty." } });
        return;
      }
      const order = {
        success: true,
        order_id: "SYNTHETIC-ROUTE-ORDER-001",
        restaurant_name: "Route Test Kitchen",
        subdomain: "test",
        status: "confirmed",
        created_at: "2026-11-19T10:00:00Z",
        subtotal: lines.reduce((total, item) => total + item.base_price * item.quantity, 0),
        items: lines.map((item) => ({ ...item })),
      };
      state.orders = [order, ...state.orders.filter((entry) => entry.order_id !== order.order_id)];
      state.cart.clear();
      await route.fulfill({ json: order });
      return;
    }
    if (path === "/api/orders" && method === "GET") {
      await route.fulfill({ json: { orders: state.orders, limit: 50, offset: 0 } });
      return;
    }
    if (path.startsWith("/api/orders/") && method === "GET") {
      const order = state.orders.find((entry) => entry.order_id === decodeURIComponent(path.split("/").at(-1)));
      await route.fulfill(order ? { json: order } : { status: 404, json: { detail: "Order not found." } });
      return;
    }
    if (path.startsWith("/api/cart/orders/") && method === "DELETE") {
      const id = decodeURIComponent(path.split("/").at(-1));
      const order = state.orders.find((entry) => entry.order_id === id);
      if (!order) {
        await route.fulfill({ status: 404, json: { detail: "Order not found." } });
        return;
      }
      order.status = "cancelled";
      await route.fulfill({ json: { success: true, order_id: id, status: "cancelled" } });
      return;
    }
    if (path === "/api/preferences" && method === "GET") {
      await route.fulfill({ json: { preferences: state.preferences } });
      return;
    }
    if (path === "/api/preferences" && method === "PATCH") {
      state.preferences = { ...state.preferences, ...request.postDataJSON() };
      await route.fulfill({ json: { preferences: state.preferences } });
      return;
    }
    if (path.startsWith("/api/")) {
      state.unexpected.push(`${method} ${path}`);
      await route.fulfill({ status: 501, json: { detail: "Unexpected API request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    state.unexpected.push(`${method} ${url.origin}${path}`);
    await route.abort("blockedbyclient");
  });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Good food. Good mood." })).toBeVisible();
  await expect(page.locator("#foodai-message")).toHaveCount(0);
  await expect(page.getByText("Your cart is empty", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "See the full menu" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Browse all dishes" })).toHaveCount(0);

  const accountMenu = page.locator("details.account-menu");
  const accountToggle = accountMenu.locator("summary");
  await accountToggle.click();
  await expect(accountMenu).toHaveAttribute("open", "");
  await accountToggle.click();
  await expect(accountMenu).not.toHaveAttribute("open", "");
  await accountToggle.click();
  await page.locator(".home-hero-copy").click();
  await expect(accountMenu).not.toHaveAttribute("open", "");
  await accountToggle.click();
  await page.keyboard.press("Escape");
  await expect(accountMenu).not.toHaveAttribute("open", "");
  await accountToggle.click();
  await accountMenu.getByRole("link", { name: "Profile and preferences" }).click();
  await expect(page).toHaveURL(/\/profile$/);
  await expect(accountMenu).not.toHaveAttribute("open", "");
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await expect(page).toHaveURL("/");

  await page.getByRole("button", { name: "Explore menu", exact: true }).click();
  await expect(page).toHaveURL(/\/menu$/);
  const salad = page.getByRole("article").filter({ hasText: "Garden Salad" });
  await page.locator(".menu-category-section").filter({ hasText: "Garden Salad" }).scrollIntoViewIfNeeded();
  await expect(salad).toHaveClass(/is-revealed/);
  await salad.getByRole("button", { name: "Add" }).click();
  await expect(salad.getByRole("button", { name: "Added to cart" })).toHaveClass(/is-added/);
  await expect(page.getByRole("link", { name: /Cart, 1 items/ })).toBeVisible();
  await expect(page.locator(".header-cart .cart-count-badge")).toHaveCSS("animation-name", "foodai-badge-pop");
  const dumplings = page.getByRole("article").filter({ hasText: "Route Test Dumplings" });
  await dumplings.getByRole("button", { name: "Add" }).click();
  await expect(page).toHaveURL(/\/menu\/route-dumpling$/);
  await page.getByRole("button", { name: "Increase quantity" }).click();
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page).toHaveURL(/\/cart$/);
  await expect(page.getByText("Route Test Dumplings", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /Cart, 3 items/ })).toBeVisible();

  await page.getByRole("button", { name: "Continue to checkout" }).click();
  await expect(page).toHaveURL(/\/checkout$/);
  await expect(page.getByText("No online payment is collected here")).toBeVisible();
  await page.getByLabel("Recipient name").fill("Synthetic Route Recipient");
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByLabel("House / building").fill("1 Test House");
  await page.getByLabel("Street / locality").fill("Test Road");
  await page.getByLabel("City").fill("Hyderabad");
  await page.getByLabel("State").fill("Telangana");
  await page.getByLabel("PIN code").fill("500001");
  state.failNextCheckout = true;
  state.expectedCheckoutResourceFailures += 1;
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByRole("alert")).toContainText("Your cart is saved; retry checkout safely.");
  await expect(page.locator(".checkout-line").filter({ hasText: "Route Test Dumplings" })).toBeVisible();
  expect(state.cart.size).toBeGreaterThan(0);
  state.delayNextCheckout = true;
  await page.getByRole("button", { name: "Place order" }).click();
  const placeOrderButton = page.getByRole("button", { name: "Placing order..." });
  await expect(placeOrderButton).toBeDisabled();
  await placeOrderButton.evaluate((button) => button.click());
  await expect(page).toHaveURL(/\/orders\/SYNTHETIC-ROUTE-ORDER-001$/);
  expect(state.checkoutKeys).toHaveLength(2);
  expect(state.checkoutKeys[0]).toBe(state.checkoutKeys[1]);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Thank you for your order." })).toBeVisible();

  await page.getByRole("link", { name: "My Orders", exact: true }).click();
  await expect(page).toHaveURL(/\/orders$/);
  await expect(page.getByText("SYNTHETIC-ROUTE-ORDER-001")).toBeVisible();
  await page.getByRole("button", { name: "SYNTHETIC-ROUTE-ORDER-001" }).click();
  await expect(page).toHaveURL(/\/orders\/SYNTHETIC-ROUTE-ORDER-001$/);
  await page.getByRole("button", { name: "Cancel order" }).click();
  await expect(page.getByText("cancelled", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Profile", exact: true }).click();
  await expect(page).toHaveURL(/\/profile$/);
  await expect(page.getByRole("heading", { name: USER.email })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Your saved food preferences" })).toBeVisible();
  await expect(page.getByText("South Indian", { exact: true })).toBeVisible();
  await page.getByLabel("Dietary preference").fill("vegan");
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByRole("status").filter({ hasText: "saved to your account" })).toBeVisible();
  await expect(page.locator(".saved-preference-row").filter({ hasText: "Dietary preference" })).toContainText("vegan");
  await page.reload();
  await expect(page.locator(".saved-preference-row").filter({ hasText: "Dietary preference" })).toContainText("vegan");

  await page.goBack();
  await expect(page).toHaveURL(/\/orders\/SYNTHETIC-ROUTE-ORDER-001$/);
  await page.goForward();
  await expect(page).toHaveURL(/\/profile$/);

  await expect(page.getByRole("link", { name: "Home", exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("navigation", { name: "Mobile navigation" })).toBeVisible();
  await accountToggle.click();
  await expect(accountMenu).toHaveAttribute("open", "");
  await page.getByRole("navigation", { name: "Mobile navigation" }).getByRole("link", { name: "Home" }).click();
  await expect(page).toHaveURL("/");
  await expect(accountMenu).not.toHaveAttribute("open", "");
  await accountToggle.click();
  await page.keyboard.press("Escape");
  await expect(accountMenu).not.toHaveAttribute("open", "");
  const dimensions = await page.evaluate(() => ({ width: document.documentElement.scrollWidth, viewport: window.innerWidth }));
  expect(dimensions.width).toBeLessThanOrEqual(dimensions.viewport);
  await page.getByRole("navigation", { name: "Mobile navigation" }).getByRole("link", { name: "Home" }).click();
  await page.emulateMedia({ reducedMotion: "reduce" });
  const motionState = await page.evaluate(() => ({
    reduced: matchMedia("(prefers-reduced-motion: reduce)").matches,
    routeAnimation: getComputedStyle(document.querySelector(".routed-page-content")).animationName,
    revealOpacity: getComputedStyle(document.querySelector(".scroll-reveal")).opacity,
  }));
  expect(motionState).toEqual({ reduced: true, routeAnimation: "none", revealOpacity: "1" });
  expect(state.unexpected).toEqual([]);
  expect(state.requests).toContain("POST /api/cart/checkout");
  expect(state.requests).toContain("GET /api/orders");
  expect(state.requests).toContain("GET /api/orders/SYNTHETIC-ROUTE-ORDER-001");
  expect(state.requests).toContain("PATCH /api/preferences");
  expect(state.requests.filter((request) => request === "GET /api/preferences").length).toBeGreaterThanOrEqual(2);
  await accountToggle.click();
  await accountMenu.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  expect(state.requests).toContain("POST /api/auth/logout");
  expect(pageErrors).toEqual([]);
});
