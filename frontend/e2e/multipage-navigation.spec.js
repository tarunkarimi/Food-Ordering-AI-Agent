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
    expectedCouponResourceFailures: 0,
    preferences: { cuisine_preference: "South Indian", dietary_preference: "vegetarian" },
    couponRedemptions: 0,
    loyaltyRedemptions: 0,
    pricingPreviewKeys: [],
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
      if (state.expectedCouponResourceFailures > 0 && text.includes("422 (Unprocessable Entity)")) {
        state.expectedCouponResourceFailures -= 1;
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
      if (body.coupon_code) expect(body.coupon_code).toBe("SAVE10");
      expect(body.loyalty_points).toBe(10);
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
      order.discount_amount = body.coupon_code ? Math.round(order.subtotal * 10) / 100 : 0;
      order.loyalty_discount_amount = (body.loyalty_points || 0) * 0.5;
      order.loyalty_points_redeemed = body.loyalty_points || 0;
      order.final_total = order.subtotal - order.discount_amount - order.loyalty_discount_amount;
      order.coupon_code = body.coupon_code || null;
      if (body.coupon_code) state.couponRedemptions += 1;
      if (body.loyalty_points) state.loyaltyRedemptions += 1;
      state.orders = [order, ...state.orders.filter((entry) => entry.order_id !== order.order_id)];
      state.cart.clear();
      await route.fulfill({ json: order });
      return;
    }
    if (path === "/api/offers" && method === "GET") {
      await route.fulfill({ json: { offers: [{
        code: "SAVE10",
        description: "10% off your eligible item subtotal.",
        type: "percentage",
        amount: "10.00",
        minimum_order_value: "0.00",
        maximum_discount: "50.00",
        expires_at: null,
      }] } });
      return;
    }
    if (path === "/api/offers/validate" && method === "POST") {
      const { coupon_code: code, loyalty_points: points = 0 } = request.postDataJSON();
      if (points) state.pricingPreviewKeys.push(request.headers()["idempotency-key"]);
      if (code && code !== "SAVE10") {
        await route.fulfill({ status: 422, json: { detail: { message: "This coupon code is not valid." } } });
        return;
      }
      const itemSubtotal = [...state.cart.values()].reduce((total, item) => total + item.base_price * item.quantity, 0);
      const discount = code ? Math.round(itemSubtotal * 10) / 100 : 0;
      const eligibleSubtotal = itemSubtotal - discount;
      const loyaltyDiscount = points * 0.5;
      if (loyaltyDiscount > eligibleSubtotal * 0.25) {
        await route.fulfill({ status: 422, json: { detail: { message: "The requested points exceed the order redemption limit." } } });
        return;
      }
      await route.fulfill({ json: {
        coupon_code: code || null,
        description: "10% off your eligible item subtotal.",
        price_breakdown: {
          item_subtotal: itemSubtotal.toFixed(2),
          eligible_subtotal: eligibleSubtotal.toFixed(2),
          promotion_discount: discount.toFixed(2),
          loyalty_discount: loyaltyDiscount.toFixed(2),
          loyalty_points_redeemed: points,
          final_total: (eligibleSubtotal - loyaltyDiscount).toFixed(2),
          currency: "INR",
        },
      } });
      return;
    }
    if (path === "/api/offers/loyalty" && method === "GET") {
      await route.fulfill({ json: {
        available_points: 40,
        lifetime_earned_points: 0,
        lifetime_redeemed_points: 0,
        enabled: true,
        earning_configured: true,
        redemption_configured: true,
        minimum_redemption_points: 10,
        max_redemption_points_per_order: 100,
        max_redemption_percent: "25",
        redemption_currency_per_point: "0.50",
        transactions: [],
      } });
      return;
    }
    if (path === "/api/orders" && method === "GET") {
      await route.fulfill({ json: { orders: state.orders, limit: 50, offset: 0 } });
      return;
    }
    if (path === "/api/operations/orders/SYNTHETIC-ROUTE-ORDER-001/delivery-tracking" && method === "GET") {
      const order = state.orders.find((entry) => entry.order_id === "SYNTHETIC-ROUTE-ORDER-001");
      await route.fulfill({ json: { order_id: "SYNTHETIC-ROUTE-ORDER-001", status: order?.status || "confirmed", delivery_partner: null, location: null, history: [] } });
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
    if (/^\/api\/operations\/orders\/[^/]+\/substitutions$/.test(path) && method === "GET") {
      await route.fulfill({ json: { items: [] } });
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
  await page.getByLabel("Coupon code").fill("WRONG");
  state.expectedCouponResourceFailures += 1;
  await page.locator(".coupon-entry").getByRole("button", { name: "Apply" }).click();
  await expect(page.getByRole("alert")).toContainText("This coupon code is not valid.");
  await page.getByLabel("Coupon code").fill("SAVE10");
  await page.locator(".coupon-entry").getByRole("button", { name: "Apply" }).click();
  await expect(page.locator(".coupon-applied")).toContainText("SAVE10 applied");

  await page.getByRole("button", { name: "Continue to checkout" }).click();
  await expect(page).toHaveURL(/\/checkout$/);
  await expect(page.getByLabel("Cash on delivery")).toBeVisible();
  await expect(page.getByLabel("Secure online payment")).toBeVisible();
  await expect(page.locator(".loyalty-balance")).toContainText("40");
  await page.getByLabel("Points to redeem").fill("10");
  await page.getByRole("button", { name: "Preview points" }).click();
  await expect(page.getByText("Coupon-eligible subtotal", { exact: true })).toBeVisible();
  await expect(page.getByText("Loyalty discount", { exact: true })).toBeVisible();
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
  await page.getByRole("button", { name: "Preview points" }).click();
  await expect(page.getByText("10 points selected for this checkout.")).toBeVisible();
  expect(state.pricingPreviewKeys[1]).toBe(state.checkoutKeys[0]);
  state.delayNextCheckout = true;
  await page.getByRole("button", { name: "Place order" }).click();
  const placeOrderButton = page.getByRole("button", { name: "Placing order..." });
  await expect(placeOrderButton).toBeDisabled();
  await placeOrderButton.evaluate((button) => button.click());
  await expect(page).toHaveURL(/\/orders\/SYNTHETIC-ROUTE-ORDER-001$/);
  expect(state.checkoutKeys).toHaveLength(2);
  expect(state.checkoutKeys[0]).toBe(state.checkoutKeys[1]);
  expect(state.couponRedemptions).toBe(1);
  expect(state.loyaltyRedemptions).toBe(1);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Thank you for your order." })).toBeVisible();

  await page.getByRole("link", { name: "My Orders", exact: true }).click();
  await expect(page).toHaveURL(/\/orders$/);
  await expect(page.getByText("SYNTHETIC-ROUTE-ORDER-001")).toBeVisible();
  await page.getByRole("button", { name: "SYNTHETIC-ROUTE-ORDER-001" }).click();
  await expect(page).toHaveURL(/\/orders\/SYNTHETIC-ROUTE-ORDER-001$/);
  await page.getByRole("button", { name: "Cancel order" }).click();
  await expect(
    page.getByRole("region", { name: "Order tracking" }).getByText("cancelled", { exact: true }),
  ).toBeVisible();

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
