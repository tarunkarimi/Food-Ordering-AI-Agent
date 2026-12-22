import { expect, test } from "@playwright/test";

const owner = {
  id: 991011,
  email: "grocery-owner@test.local",
  roles: [{ role: "restaurant_owner", restaurant_subdomain: "fresh-mart" }],
};

test("grocery owner manages a product and customer catalog reflects availability metadata", async ({ page }) => {
  const state = {
    restaurant: { subdomain: "fresh-mart", name: "Fresh Mart", business_type: "grocery", operational_status: "active", verification_status: "approved", accepting_orders: true },
    categories: [],
    items: [],
    inventory: [],
    nextId: 1,
    unexpected: [],
  };
  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "grocery-owner-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, owner);
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    if (path === "/api/auth/me") return route.fulfill({ json: owner });
    if (path === "/api/chats/state") return route.fulfill({ json: { cart: { items: [] } } });
    if (path === "/api/partner/restaurants" && method === "GET") return route.fulfill({ json: { restaurants: [state.restaurant] } });
    if (path === "/api/partner/restaurants/fresh-mart" && method === "GET") return route.fulfill({ json: state.restaurant });
    if (path.endsWith("/categories") && method === "GET") return route.fulfill({ json: { categories: state.categories } });
    if (path.endsWith("/categories") && method === "POST") { const row = { id: state.nextId++, ...request.postDataJSON(), is_active: true, display_order: 0 }; state.categories.push(row); return route.fulfill({ status: 201, json: row }); }
    if (path.endsWith("/items") && method === "GET") return route.fulfill({ json: { items: state.items } });
    if (path.endsWith("/items") && method === "POST") { const body = request.postDataJSON(); const row = { id: `fresh-mart-${state.nextId++}`, ...body, base_price: Number(body.price), category: "Fresh produce", description: "Fresh grocery product", labels: [], tags: [], variations: [], available: true, is_available: true }; state.items.push(row); return route.fulfill({ status: 201, json: row }); }
    if (path.endsWith("/inventory") && method === "GET") return route.fulfill({ json: { inventory: state.inventory } });
    if (path.endsWith("/availability") && method === "GET") return route.fulfill({ json: { accepting_orders: true, temporary_closure_reason: "", schedules: [] } });
    if (path.endsWith("/staff") && method === "GET") return route.fulfill({ json: { staff: [] } });
    if (path.endsWith("/promotions") && method === "GET") return route.fulfill({ json: { promotions: [] } });
    if (path.endsWith("/brands") && method === "GET") return route.fulfill({ json: { brands: [] } });
    if (path.endsWith("/reviews") && method === "GET") return route.fulfill({ json: { reviews: [], average_rating: null, total: 0 } });
    if (path.endsWith("/analytics")) return route.fulfill({ json: { days: 30, summary: { total_orders: 0, gross_sales: "0", average_order_value: "0" }, trend: [] } });
    if (path === "/menu-api/restaurants/fresh-mart") return route.fulfill({ json: { subdomain: "fresh-mart", name: "Fresh Mart", restaurant_name: "Fresh Mart", business_type: "grocery", items: state.items, categories: state.categories, item_count: state.items.length, total_item_count: state.items.length, available_item_count: state.items.filter((item) => item.is_available).length } });
    if (path === "/api/restaurants/favorites") return route.fulfill({ json: { favorites: [] } });
    if (path.startsWith("/api/")) { state.unexpected.push(`${method} ${path}`); return route.fulfill({ status: 404, json: { detail: "Unexpected isolated API request." } }); }
    if (url.origin === "http://127.0.0.1:5173") return route.continue();
    return route.abort();
  });

  await page.goto("/partner");
  await expect(page.getByRole("heading", { name: "Manage your restaurant" })).toBeVisible();
  await page.getByPlaceholder("New category").fill("Fresh produce");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByPlaceholder("Product or item name").fill("Bananas");
  await page.locator("select").nth(1).selectOption({ label: "Fresh produce" });
  await page.getByPlaceholder("Price").fill("45");
  await page.getByPlaceholder("Unit (kg, pack, each)").fill("kg");
  await page.getByRole("button", { name: "Create item" }).click();
  expect(state.items[0]).toMatchObject({ title: "Bananas", unit_label: "kg", substitution_policy: "ask_customer" });

  await page.goto("/restaurants/fresh-mart");
  const catalog = await page.evaluate(async () => (await fetch("/menu-api/restaurants/fresh-mart")).json());
  expect(catalog.business_type).toBe("grocery");
  expect(catalog.items[0]).toMatchObject({ title: "Bananas", unit_label: "kg", available: true });
  expect(state.unexpected).toEqual([]);
});
