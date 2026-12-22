import { expect, test } from "@playwright/test";

const ADMIN = { id: 991001, email: "batch12-admin@example.test", phone: null, roles: [{ role: "administrator" }] };
const PARTNER = { id: 991002, email: "batch12-partner@example.test", phone: null, roles: [{ role: "delivery_partner" }] };
const CUSTOMER = { id: 991003, email: "batch12-customer@example.test", phone: null, roles: [] };

async function seedSession(page, user) {
  await page.addInitScript(({ user }) => {
    localStorage.setItem("food_agent_access_token", "batch12-browser-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { user });
}

async function mockCommon(page, user) {
  await seedSession(page, user);
  // Keep unrelated application startup requests inside this isolated browser test.
  // Specific routes registered by each test take precedence over this fallback.
  await page.route("**/api/**", (route) => route.fulfill({ json: {} }));
  await page.route("**/api/auth/me", (route) => route.fulfill({ json: user }));
  await page.route("**/api/chats/state**", (route) => route.fulfill({ json: { cart: { items: [] } } }));
  await page.route("**/menu-api/**", (route) => route.fulfill({ json: { restaurant_name: "Batch 12 Test Restaurant", subdomain: "test", items: [] } }));
}

test("administrator creates a delivery zone and assigns partner coverage", async ({ page }) => {
  const state = { zones: [], partners: [{ user_id: PARTNER.id, status: "approved", is_online: false, zone_ids: [] }] };
  await mockCommon(page, ADMIN);
  await page.route("**/api/operations/admin/delivery/zones", async (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { zones: state.zones } });
    const body = route.request().postDataJSON();
    state.zones = [{ id: 1, ...body }];
    return route.fulfill({ status: 201, json: state.zones[0] });
  });
  await page.route("**/api/operations/admin/delivery/partners", (route) => route.fulfill({ json: { partners: state.partners } }));
  await page.route("**/api/operations/admin/delivery/partners/*/zones/*", async (route) => {
    if (route.request().method() === "POST") state.partners[0].zone_ids = [1];
    if (route.request().method() === "DELETE") state.partners[0].zone_ids = [];
    return route.fulfill({ status: route.request().method() === "DELETE" ? 204 : 201, json: { assigned: true } });
  });

  await page.goto("/ops/admin/delivery-zones");
  await expect(page.getByRole("heading", { name: "Delivery zones" })).toBeVisible();
  await page.getByLabel("Zone name").fill("Central Hyderabad");
  await page.getByLabel("Postal codes (comma or space separated)").fill("500001, 500002");
  await page.getByRole("button", { name: "Create zone" }).click();
  await expect(page.getByText("Central Hyderabad")).toBeVisible();
  const coverage = page.getByRole("checkbox", { name: /Partner 991002/ });
  if (!(await coverage.isChecked())) await page.getByText(/Partner 991002/).click({ force: true });
  await expect(coverage).toBeChecked();
  await expect(page.getByText(/Zone assigned to partner 991002/)).toBeVisible();
});

test("delivery partner can see online state and claim an eligible pickup", async ({ page }) => {
  const state = { claimed: false, online: true };
  await mockCommon(page, PARTNER);
  await page.route("**/api/operations/delivery/profile", async (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { profile: { user_id: PARTNER.id, status: "approved", is_online: state.online, phone: null, vehicle_type: "bike" } } });
    return route.fulfill({ json: { profile: { user_id: PARTNER.id, status: "approved", is_online: state.online } } });
  });
  await page.route("**/api/operations/delivery/stats", (route) => route.fulfill({ json: { active: state.claimed ? 1 : 0, delivered: 0, total: state.claimed ? 1 : 0 } }));
  await page.route("**/api/operations/delivery/orders", (route) => route.fulfill({ json: { orders: [{ order_id: "B12-BROWSER-001", restaurant_name: "Test Restaurant", status: state.claimed ? "assigned_to_delivery" : "ready_for_pickup", available_to_claim: !state.claimed, total_items: 1, final_total: "100.00" }] } }));
  await page.route("**/api/operations/delivery/orders/B12-BROWSER-001/claim", async (route) => { state.claimed = true; return route.fulfill({ json: { order: { order_id: "B12-BROWSER-001", status: "assigned_to_delivery" }, replayed: false } }); });
  await page.goto("/ops/delivery");
  await expect(page.getByRole("heading", { name: "Delivery dashboard" })).toBeVisible();
  await expect(page.getByText("approved")).toBeVisible();
  await page.getByRole("button", { name: "Claim delivery" }).click();
  await expect(page.getByRole("button", { name: "Accept delivery" })).toBeVisible();
});

test("delivery partner can report a failed attempt with reason and note", async ({ page }) => {
  const state = { status: "out_for_delivery", request: null };
  await mockCommon(page, PARTNER);
  await page.route("**/api/operations/delivery/profile", (route) => route.fulfill({ json: { profile: { user_id: PARTNER.id, status: "approved", is_online: true, phone: null, vehicle_type: "bike" } } }));
  await page.route("**/api/operations/delivery/stats", (route) => route.fulfill({ json: { active: 1, delivered: 0, total: 1 } }));
  await page.route("**/api/operations/delivery/orders", (route) => route.fulfill({ json: { orders: [{ order_id: "B12-BROWSER-FAILED", restaurant_name: "Test Restaurant", status: state.status, available_to_claim: false, total_items: 1, final_total: "100.00" }] } }));
  await page.route("**/api/operations/delivery/orders/B12-BROWSER-FAILED/fail", async (route) => {
    state.request = route.request().postDataJSON();
    state.status = "failed_delivery";
    return route.fulfill({ json: { order: { order_id: "B12-BROWSER-FAILED", status: state.status } } });
  });

  await page.goto("/ops/delivery");
  await expect(page.getByRole("button", { name: "Report failed delivery" })).toBeVisible();
  await page.getByRole("button", { name: "Report failed delivery" }).click();
  await expect(page.getByRole("button", { name: "Report failed delivery" })).toHaveCount(0);
  expect(state.request).toEqual({ reason: "other", note: "Reported from delivery dashboard" });
});

test("customer tracking refresh displays location and lifecycle history", async ({ page }) => {
  let refreshes = 0;
  await mockCommon(page, CUSTOMER);
  await page.route("**/api/orders/B12-BROWSER-TRACK", (route) => route.fulfill({ json: { order_id: "B12-BROWSER-TRACK", restaurant_name: "Test Restaurant", status: "out_for_delivery", subtotal: "100.00", final_total: "100.00", total_items: 1, items: [{ title: "Meal", quantity: 1, base_price: 100 }], delivery_address: { recipient_name: "Customer", house_building: "1", street_locality: "Main", city: "Hyderabad", state: "TS", postal_code: "500001" }, timeline: [] } }));
  await page.route("**/api/operations/orders/B12-BROWSER-TRACK/delivery-tracking", (route) => {
    refreshes += 1;
    return route.fulfill({ json: { order_id: "B12-BROWSER-TRACK", status: "out_for_delivery", delivery_partner: { assigned: true }, location: { latitude: refreshes > 1 ? 17.401 : 17.385, longitude: 78.486, recorded_at: "2026-12-22T10:00:00Z" }, history: [{ status: "assigned_to_delivery", at: "2026-12-22T09:00:00Z" }, { status: "out_for_delivery", at: "2026-12-22T10:00:00Z" }] } });
  });
  await page.goto("/orders/B12-BROWSER-TRACK");
  await expect(page.getByRole("heading", { name: "out for delivery" })).toBeVisible();
  await expect(page.getByText(/17\.(385|401)/)).toBeVisible();
  await expect(page.getByText("assigned to delivery")).toBeVisible();
  await page.getByRole("button", { name: "Refresh tracking" }).click();
  await expect(page.getByText(/17.401/)).toBeVisible();
  expect(refreshes).toBeGreaterThanOrEqual(2);
});
