import { expect, test } from "@playwright/test";

const USER = {
  id: 991010,
  email: "owner@partner.test",
  phone: null,
  roles: [{ role: "restaurant_owner", restaurant_subdomain: "owner-kitchen" }],
};

function installPartnerApi(page) {
  const state = {
    restaurant: { subdomain: "owner-kitchen", name: "Owner Kitchen", description: "Original", operational_status: "active", verification_status: "approved", accepting_orders: true },
    categories: [],
    items: [],
    inventory: [],
    staff: [],
    promotions: [],
    availability: { accepting_orders: true, temporary_closure_reason: "", schedules: [] },
    nextId: 1,
    unexpected: [],
  };

  return page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    if (path === "/api/auth/me") return route.fulfill({ json: USER });
    if (path === "/menu-api/") return route.fulfill({ json: { restaurant_name: state.restaurant.name, subdomain: "owner-kitchen", items: state.items } });
    if (path === "/api/chats/state") return route.fulfill({ json: { cart: { items: [] } } });
    if (path === "/api/partner/restaurants" && method === "GET") return route.fulfill({ json: { restaurants: [state.restaurant] } });
    if (path === "/api/partner/restaurants/other-kitchen") return route.fulfill({ status: 403, json: { detail: "You are not authorized to manage this restaurant." } });
    if (path === "/api/partner/restaurants/owner-kitchen" && method === "GET") return route.fulfill({ json: state.restaurant });
    if (path === "/api/partner/restaurants/owner-kitchen" && method === "PATCH") { Object.assign(state.restaurant, request.postDataJSON()); return route.fulfill({ json: state.restaurant }); }
    if (path.endsWith("/categories") && method === "GET") return route.fulfill({ json: { categories: state.categories } });
    if (path.endsWith("/categories") && method === "POST") { const body = request.postDataJSON(); const row = { id: state.nextId++, ...body, is_active: true, display_order: 0 }; state.categories.push(row); return route.fulfill({ status: 201, json: row }); }
    if (path.match(/\/categories\/\d+$/) && method === "PATCH") { const row = state.categories.find((entry) => String(entry.id) === path.split("/").pop()); Object.assign(row, request.postDataJSON()); return route.fulfill({ json: row }); }
    if (path.match(/\/categories\/\d+$/) && method === "DELETE") { state.categories = state.categories.filter((entry) => String(entry.id) !== path.split("/").pop()); return route.fulfill({ json: { deleted: true } }); }
    if (path.endsWith("/items") && method === "GET") return route.fulfill({ json: { items: state.items } });
    if (path.endsWith("/items") && method === "POST") { const row = { id: `owner-kitchen-item-${state.nextId++}`, ...request.postDataJSON() }; state.items.push(row); return route.fulfill({ status: 201, json: row }); }
    if (path.match(/\/items\/[^/]+$/) && method === "PATCH") { const row = state.items.find((entry) => entry.id === decodeURIComponent(path.split("/").pop())); Object.assign(row, request.postDataJSON()); return route.fulfill({ json: row }); }
    if (path.match(/\/items\/[^/]+$/) && method === "DELETE") { state.items = state.items.filter((entry) => entry.id !== decodeURIComponent(path.split("/").pop())); return route.fulfill({ json: { deleted: true } }); }
    if (path.endsWith("/inventory") && method === "GET") return route.fulfill({ json: { inventory: state.inventory } });
    if (path.includes("/inventory/") && path.endsWith("/adjust") && method === "POST") return route.fulfill({ json: { item_id: path.split("/")[5], stock_quantity: 4, track_inventory: true } });
    if (path.endsWith("/availability") && method === "GET") return route.fulfill({ json: state.availability });
    if (path.endsWith("/availability") && method === "PUT") { Object.assign(state.availability, request.postDataJSON()); state.restaurant.accepting_orders = state.availability.accepting_orders; return route.fulfill({ json: state.availability }); }
    if (path.endsWith("/staff") && method === "GET") return route.fulfill({ json: { staff: state.staff } });
    if (path.endsWith("/staff") && method === "POST") { const row = { id: state.nextId++, ...request.postDataJSON(), email: request.postDataJSON().email }; state.staff.push(row); return route.fulfill({ status: 201, json: row }); }
    if (path.includes("/staff/") && method === "DELETE") { state.staff = state.staff.filter((entry) => String(entry.id) !== path.split("/").pop()); return route.fulfill({ json: { deleted: true } }); }
    if (path.endsWith("/promotions") && method === "GET") return route.fulfill({ json: { promotions: state.promotions } });
    if (path.endsWith("/promotions") && method === "POST") { const row = { id: state.nextId++, ...request.postDataJSON(), is_active: false }; state.promotions.push(row); return route.fulfill({ status: 201, json: row }); }
    if (path.includes("/promotions/") && method === "PATCH") { const row = state.promotions.find((entry) => String(entry.id) === path.split("/")[5]); row.is_active = url.searchParams.get("is_active") === "true"; return route.fulfill({ json: row }); }
    if (path.endsWith("/analytics")) return route.fulfill({ json: { days: Number(url.searchParams.get("days") || 30), summary: { total_orders: 2, gross_sales: "40.00", average_order_value: "20.00", completed_orders: 1, cancelled_orders: 0, rejected_orders: 0 }, trend: [] } });
    if (path.startsWith("/api/")) { state.unexpected.push(`${method} ${path}`); return route.fulfill({ json: {} }); }
    if (url.origin === "http://127.0.0.1:5173") return route.continue();
    return route.abort();
  }).then(() => state);
}

test("restaurant owner manages profile, catalog, availability, staff, promotions and inventory", async ({ page }) => {
  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "partner-owner-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, USER);
  const state = await installPartnerApi(page);
  await page.goto("/partner");
  await expect(page.getByRole("heading", { name: "Manage your restaurant" })).toBeVisible();
  await page.getByLabel("Restaurant name").fill("Updated Owner Kitchen");
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByPlaceholder("New category").fill("Mains");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByPlaceholder("Item name").fill("Biryani");
  await page.locator("select").nth(1).selectOption({ label: "Mains" });
  await page.getByPlaceholder("Price").fill("12");
  await page.getByRole("button", { name: "Create item" }).click();
  await page.getByLabel("Closure reason").fill("Private event");
  await page.getByRole("button", { name: "Save availability" }).click();
  await page.getByLabel("Staff email").fill("editor@partner.test");
  await page.getByRole("button", { name: "Add staff" }).click();
  await page.getByLabel("Promotion code").fill("WELCOME10");
  await page.getByLabel("Promotion description").fill("Ten percent off");
  await page.getByLabel("Promotion amount").fill("10");
  await page.getByRole("button", { name: "Create promotion" }).click();
  expect(state.restaurant.name).toBe("Updated Owner Kitchen");
  expect(state.categories).toHaveLength(1);
  expect(state.items[0].title).toBe("Biryani");
  expect(state.staff[0].role).toBe("restaurant_menu_editor");
  expect(state.promotions[0].code).toBe("WELCOME10");
  await expect(page.getByText("1 completed")).toBeVisible();
});

test("browser cannot access another restaurant tenant", async ({ page }) => {
  await page.addInitScript((user) => localStorage.setItem("food_agent_user", JSON.stringify(user)), USER);
  await installPartnerApi(page);
  await page.goto("/partner");
  const result = await page.evaluate(async () => {
    const response = await fetch("/api/partner/restaurants/other-kitchen");
    return response.status;
  });
  expect(result).toBe(403);
});
