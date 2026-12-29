import { spawnSync } from "node:child_process";
import process from "node:process";
import { resolve } from "node:path";
import { expect, request, test } from "@playwright/test";
import {
  enableInternalCatalogForPage,
  getInternalCatalog,
} from "./helpers/internalCatalog.js";

const backendDirectory = resolve(process.cwd(), "..", "backend");
const python = resolve(backendDirectory, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const groceryDbSupport = resolve(backendDirectory, "scripts", "grocery_substitution_e2e_db_support.py");

function substitutionSnapshot(orderId, itemId, userId) {
  const result = spawnSync(python, [groceryDbSupport], {
    cwd: backendDirectory,
    input: JSON.stringify({ mode: "snapshot", order_id: orderId, item_id: itemId, user_id: userId }),
    encoding: "utf8",
    windowsHide: true,
    env: process.env,
  });
  const value = JSON.parse(result.stdout || "{}");
  if (result.status !== 0 || value.ok === false) throw new Error(`Disposable substitution persistence check failed (${value.category || result.status}).`);
  return value;
}

function designatedCredentials() {
  const source = [
    "import ast,json,pathlib",
    "m=ast.parse(pathlib.Path('scripts/provision_e2e_user.py').read_text())",
    "v={t.id:ast.literal_eval(n.value) for n in m.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Constant) for t in n.targets if isinstance(t,ast.Name)}",
    "print(json.dumps({'email':v['BATCH12_CUSTOMER_EMAIL'],'password':v['BATCH12_PASSWORD']}))",
  ].join("\n");
  const result = spawnSync(python, ["-c", source], { cwd: backendDirectory, encoding: "utf8", windowsHide: true });
  if (result.status !== 0) throw new Error("The designated disposable E2E account source failed.");
  return JSON.parse(result.stdout);
}

function batch12StoreCredentials() {
  const source = [
    "import ast,json,pathlib",
    "m=ast.parse(pathlib.Path('scripts/provision_e2e_user.py').read_text())",
    "v={t.id:ast.literal_eval(n.value) for n in m.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Constant) for t in n.targets if isinstance(t,ast.Name)}",
    "print(json.dumps({'email':v['BATCH12_STORE_EMAIL'],'password':v['BATCH12_PASSWORD']}))",
  ].join("\n");
  const result = spawnSync(python, ["-c", source], { cwd: backendDirectory, encoding: "utf8", windowsHide: true });
  if (result.status !== 0) throw new Error("The isolated Batch 12 store account source failed.");
  return JSON.parse(result.stdout);
}

function batch12PartnerCredentials(letter) {
  const source = [
    "import ast,json,pathlib",
    "m=ast.parse(pathlib.Path('scripts/provision_e2e_user.py').read_text())",
    "v={t.id:ast.literal_eval(n.value) for n in m.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Constant) for t in n.targets if isinstance(t,ast.Name)}",
    `print(json.dumps({'email':v['BATCH12_PARTNER_${letter}_EMAIL'],'password':v['BATCH12_PASSWORD']}))`,
  ].join("\n");
  const result = spawnSync(python, ["-c", source], { cwd: backendDirectory, encoding: "utf8", windowsHide: true });
  if (result.status !== 0) throw new Error("An isolated Batch 12 delivery account source failed.");
  return JSON.parse(result.stdout);
}

function batch12AdminCredentials() {
  const source = [
    "import ast,json,pathlib",
    "m=ast.parse(pathlib.Path('scripts/provision_e2e_user.py').read_text())",
    "v={t.id:ast.literal_eval(n.value) for n in m.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Constant) for t in n.targets if isinstance(t,ast.Name)}",
    "print(json.dumps({'email':v['BATCH12_ADMIN_EMAIL'],'password':v['BATCH12_PASSWORD']}))",
  ].join("\n");
  const result = spawnSync(python, ["-c", source], { cwd: backendDirectory, encoding: "utf8", windowsHide: true });
  if (result.status !== 0) throw new Error("The isolated Batch 12 administrator account source failed.");
  return JSON.parse(result.stdout);
}

function provisionIsolatedAccounts() {
  const testDatabaseUrl = process.env.DATABASE_URL;
  if (!testDatabaseUrl) throw new Error("The explicitly designated disposable browser database is not configured.");
  const result = spawnSync(python, ["scripts/provision_e2e_user.py"], {
    cwd: backendDirectory,
    encoding: "utf8",
    windowsHide: true,
    env: {
      ...process.env,
      DATABASE_URL: "postgresql+psycopg://application:unused@application.invalid:5432/runtime_unused",
      TEST_DATABASE_URL: testDatabaseUrl,
      TEST_DATABASE_NAME: "food_ordering_ci",
      TEST_DATABASE_CONFIRMATION: "I_ACKNOWLEDGE_TEST_DATABASE:food_ordering_ci",
    },
  });
  if (result.status !== 0) throw new Error("Isolated Batch 12 browser identities could not be provisioned in the disposable database.");
}

test("authenticated live grocery discovery, preference, checkout, and tracking entry", async ({ page }) => {
  provisionIsolatedAccounts();
  const credentials = designatedCredentials();
  const api = await request.newContext({ baseURL: "http://127.0.0.1:8001" });
  const login = await api.post("/api/auth/login", { data: credentials });
  expect(login.status()).toBe(200);
  const loginBody = await login.json();
  const clearedCart = await api.delete("/api/cart", {
    headers: { Authorization: `Bearer ${loginBody.access_token}` },
  });
  expect(clearedCart.status()).toBe(200);
  // Fixture tenants are hidden from ordinary customer discovery; authorized
  // internal catalog access preserves the disposable grocery E2E workflow.
  const publicMenu = await request.newContext({ baseURL: "http://127.0.0.1:8002" });
  const publicStores = await publicMenu.get("/restaurants?limit=100");
  expect(publicStores.status()).toBe(200);
  expect(
    (await publicStores.json()).restaurants.some((item) => item.subdomain === "grocery-027eb3c8dc"),
  ).toBe(false);
  await publicMenu.dispose();
  await enableInternalCatalogForPage(page);
  const stores = await getInternalCatalog(page.request, "/restaurants?limit=100&business_type=grocery");
  expect(stores.status()).toBe(200);
  const grocery = (await stores.json()).restaurants.find((item) =>
    item.subdomain === "grocery-027eb3c8dc" && item.cuisine_types?.includes("grocery")
  );
  expect(grocery).toBeTruthy();
  const catalog = await getInternalCatalog(
    page.request,
    `/restaurants/${encodeURIComponent(grocery.subdomain)}`,
  );
  expect(catalog.status()).toBe(200);
  const catalogBody = await catalog.json();
  // The disposable fixture keeps its first product at zero tracked stock so
  // the out-of-stock substitution path is testable. Use its stocked partner
  // product for the checkout journey.
  expect(catalogBody.items.some((item) => item.title === "Organic Pears")).toBe(true);

  const storeLogin = await api.post("/api/auth/login", { data: batch12StoreCredentials() });
  expect(storeLogin.status()).toBe(200);
  const storeBody = await storeLogin.json();
  const inventoryResponse = await api.get(`/api/partner/restaurants/${encodeURIComponent(grocery.subdomain)}/inventory`, {
    headers: { Authorization: `Bearer ${storeBody.access_token}` },
  });
  expect(inventoryResponse.status()).toBe(200);
  const inventory = (await inventoryResponse.json()).inventory;
  for (const item of catalogBody.items) {
    const row = inventory.find((entry) => entry.item_id === item.id);
    const delta = Math.max(1, 10 - Number(row?.stock_quantity || 0));
    const adjusted = await api.post(`/api/partner/restaurants/${encodeURIComponent(grocery.subdomain)}/inventory/${encodeURIComponent(item.id)}/adjust`, {
      headers: { Authorization: `Bearer ${storeBody.access_token}` },
      data: { delta, reason: "Batch 12 disposable browser fixture stock" },
    });
    expect(adjusted.status()).toBe(200);
  }
  await api.dispose();

  const stockedCatalogResponse = await getInternalCatalog(
    page.request,
    `/restaurants/${encodeURIComponent(grocery.subdomain)}`,
  );
  expect(stockedCatalogResponse.status()).toBe(200);
  const stockedCatalog = await stockedCatalogResponse.json();
  const product = stockedCatalog.items.find((item) =>
    item.title === "Organic Pears" && item.available !== false && item.is_available !== false
  );
  expect(product).toBeTruthy();

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: loginBody.access_token, user: loginBody.user });

  await page.goto(`/restaurants/${encodeURIComponent(grocery.subdomain)}`);
  await expect(page.getByRole("heading", { name: catalogBody.name })).toBeVisible();
  await page.goto(`/menu/${encodeURIComponent(product.id)}`);
  await page.getByRole("button", { name: "Add to cart" }).click();
  await page.getByRole("link", { name: /Cart/ }).click();
  await page.getByRole("button", { name: "Continue to checkout" }).click();
  await page.getByLabel("If an item is unavailable").selectOption("ask_customer");
  await page.getByRole("button", { name: "Place order" }).click();
  await page.getByLabel("Recipient name").fill("Live Grocery Recipient");
  await page.getByLabel("Mobile number").fill("98765 43210");
  await page.getByLabel("House / building").fill("12 Live Test House");
  await page.getByLabel("Street / locality").fill("Disposable Test Road");
  await page.getByLabel("City").fill("Hyderabad");
  await page.getByLabel("State").fill("Telangana");
  await page.getByLabel("PIN code").fill("500001");
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByRole("heading", { name: "Thank you for your order." })).toBeVisible({ timeout: 30000 });
  await expect(page.locator(".order-status-badge")).toContainText("confirmed");

  const orderResponse = await page.request.get(`http://127.0.0.1:8001/api/orders/${encodeURIComponent(page.url().split("/").at(-1))}`, {
    headers: { Authorization: `Bearer ${loginBody.access_token}` },
  });
  expect(orderResponse.status()).toBe(200);
  const order = await orderResponse.json();
  const orderId = order.order_id;
  expect(orderId).toMatch(/^ORD-/);
  expect(Number(order.subtotal)).toBe(Number(order.final_total));
  expect(order.items).toHaveLength(1);

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: storeBody.access_token, user: storeBody.user });
  await page.goto("/ops/restaurant");
  await expect(page.getByRole("heading", { name: "Fulfilment dashboard" })).toBeVisible();
  const storeOrder = page.getByRole("article").filter({ hasText: orderId });
  await expect(storeOrder).toBeVisible();
  const replacement = catalogBody.items.find((item) => item.title === "Organic Apples");
  expect(replacement).toBeTruthy();
  const selection = storeOrder.getByLabel(`Replacement for ${product.title}`);
  await selection.selectOption(String(replacement.id));
  await storeOrder.getByRole("button", { name: "Propose" }).click();
  await expect(storeOrder.getByText("No items require a substitution decision.")).toBeVisible();

  let proposalItem;
  await expect.poll(async () => {
    const response = await page.request.get(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/substitutions`, {
      headers: { Authorization: `Bearer ${loginBody.access_token}` },
    });
    if (response.status() !== 200) return `http-${response.status()}`;
    proposalItem = (await response.json()).items[0];
    return proposalItem?.substitution_status;
  }).toBe("proposed");
  expect(proposalItem.substitute_item_id).toBe(replacement.id);
  const beforeDecision = substitutionSnapshot(orderId, proposalItem.order_item_id, loginBody.user.id);

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: loginBody.access_token, user: loginBody.user });
  await page.goto(`/orders/${encodeURIComponent(orderId)}`);
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("approved", { exact: true })).toBeVisible();

  const decidedOrder = await page.request.get(`http://127.0.0.1:8001/api/orders/${encodeURIComponent(orderId)}`, {
    headers: { Authorization: `Bearer ${loginBody.access_token}` },
  });
  expect(decidedOrder.status()).toBe(200);
  const decided = await decidedOrder.json();
  expect(Number(decided.subtotal)).not.toBe(Number(order.subtotal));
  expect(decided.items[0].item_id).toBe(replacement.id);
  expect(decided.items[0].substitution_status).toBe("approved");
  const persistedDecision = substitutionSnapshot(orderId, proposalItem.order_item_id, loginBody.user.id);
  expect(persistedDecision.item.substitution_status).toBe("approved");
  expect(persistedDecision.order.final_total).toBe(Number(decided.final_total));
  expect(persistedDecision.inventory[String(product.id)]).toBe(beforeDecision.inventory[String(product.id)] + 1);
  expect(persistedDecision.inventory[String(replacement.id)]).toBe(beforeDecision.inventory[String(replacement.id)] - 1);
  expect(persistedDecision.events.filter((event) => event.action === "decision")).toHaveLength(1);

  const decisionKey = `customer-sub:${orderId}:${proposalItem.order_item_id}:approve`;
  const replay = await page.request.post(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/substitutions/${proposalItem.order_item_id}/decision`, {
    headers: { Authorization: `Bearer ${loginBody.access_token}`, "Idempotency-Key": decisionKey },
    data: { approved: true },
  });
  expect(replay.status()).toBe(200);
  const conflictingReplay = await page.request.post(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/substitutions/${proposalItem.order_item_id}/decision`, {
    headers: { Authorization: `Bearer ${loginBody.access_token}`, "Idempotency-Key": decisionKey },
    data: { approved: false },
  });
  expect(conflictingReplay.status()).toBe(409);

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: storeBody.access_token, user: storeBody.user });
  await page.goto("/ops/restaurant");
  const fulfilmentOrder = page.getByRole("article").filter({ hasText: orderId });
  await fulfilmentOrder.getByRole("button", { name: "Start preparing" }).click();
  await fulfilmentOrder.getByRole("button", { name: "Ready for pickup" }).click();

  const partnerLogin = await page.request.post("http://127.0.0.1:8001/api/auth/login", { data: batch12PartnerCredentials("A") });
  expect(partnerLogin.status()).toBe(200);
  const partner = await partnerLogin.json();
  const adminLogin = await page.request.post("http://127.0.0.1:8001/api/auth/login", { data: batch12AdminCredentials() });
  expect(adminLogin.status()).toBe(200);
  const admin = await adminLogin.json();
  const zonesResponse = await page.request.get("http://127.0.0.1:8001/api/operations/admin/delivery/zones", {
    headers: { Authorization: `Bearer ${admin.access_token}` },
  });
  expect(zonesResponse.status()).toBe(200);
  const serviceZone = (await zonesResponse.json()).zones.find((zone) => zone.is_active && zone.postal_codes.includes("500001"));
  expect(serviceZone).toBeTruthy();
  for (const account of [partner, await (await page.request.post("http://127.0.0.1:8001/api/auth/login", { data: batch12PartnerCredentials("B") })).json()]) {
    const assigned = await page.request.post(`http://127.0.0.1:8001/api/operations/admin/delivery/partners/${account.user.id}/zones/${serviceZone.id}`, {
      headers: { Authorization: `Bearer ${admin.access_token}` },
    });
    expect([201, 409]).toContain(assigned.status());
  }
  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: partner.access_token, user: partner.user });
  await page.goto("/ops/delivery");
  const deliveryOrder = page.getByRole("article").filter({ hasText: orderId });
  await deliveryOrder.getByRole("button", { name: "Claim delivery" }).click();
  await deliveryOrder.getByRole("button", { name: "Accept delivery" }).click();
  await deliveryOrder.getByRole("button", { name: "Mark picked up" }).click();
  await deliveryOrder.getByRole("button", { name: "Start delivery" }).click();
  const location = await page.request.post(`http://127.0.0.1:8001/api/operations/delivery/orders/${encodeURIComponent(orderId)}/location`, {
    headers: { Authorization: `Bearer ${partner.access_token}` },
    data: { latitude: 17.401, longitude: 78.486 },
  });
  expect(location.status()).toBe(200);
  await deliveryOrder.getByRole("button", { name: "Request customer OTP" }).click();
  const otp = page.getByLabel("Delivery OTP");
  await expect(otp).toHaveValue(/^\d{6}$/);
  await deliveryOrder.getByRole("button", { name: "Verify delivery" }).click();

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: loginBody.access_token, user: loginBody.user });
  await page.goto(`/orders/${encodeURIComponent(orderId)}`);
  await expect(page.locator(".order-status-badge")).toContainText("delivered");
  const tracking = await page.request.get(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/delivery-tracking`, {
    headers: { Authorization: `Bearer ${loginBody.access_token}` },
  });
  expect(tracking.status()).toBe(200);
  const trackingBody = await tracking.json();
  expect(trackingBody.status).toBe("delivered");
  expect(trackingBody.location).toMatchObject({ latitude: 17.401, longitude: 78.486 });
  expect(trackingBody.history.map((entry) => entry.status)).toEqual(expect.arrayContaining(["ready_for_pickup", "assigned_to_delivery", "delivery_accepted", "picked_up", "out_for_delivery", "delivered"]));
});

test("authenticated failed grocery delivery is recovered to a replacement partner and completed", async ({ page }) => {
  provisionIsolatedAccounts();
  const customerCredentials = designatedCredentials();
  const api = await request.newContext({ baseURL: "http://127.0.0.1:8001" });
  const customerLogin = await api.post("/api/auth/login", { data: customerCredentials });
  expect(customerLogin.status()).toBe(200);
  const customer = await customerLogin.json();
  await api.delete("/api/cart", { headers: { Authorization: `Bearer ${customer.access_token}` } });
  const storeLogin = await api.post("/api/auth/login", { data: batch12StoreCredentials() });
  expect(storeLogin.status()).toBe(200);
  const store = await storeLogin.json();
  await enableInternalCatalogForPage(page);
  const grocery = "grocery-027eb3c8dc";
  const catalogResponse = await getInternalCatalog(page.request, `/restaurants/${grocery}`);
  expect(catalogResponse.status()).toBe(200);
  const catalog = await catalogResponse.json();
  const stock = await api.get(`/api/partner/restaurants/${grocery}/inventory`, {
    headers: { Authorization: `Bearer ${store.access_token}` },
  });
  expect(stock.status()).toBe(200);
  for (const item of catalog.items) {
    const existing = (await stock.json()).inventory.find((row) => row.item_id === item.id);
    const delta = Math.max(1, 10 - Number(existing?.stock_quantity || 0));
    const adjustment = await api.post(`/api/partner/restaurants/${grocery}/inventory/${encodeURIComponent(item.id)}/adjust`, {
      headers: { Authorization: `Bearer ${store.access_token}` },
      data: { delta, reason: "Batch 12 failed-delivery browser fixture stock" },
    });
    expect(adjustment.status()).toBe(200);
  }
  const refreshedCatalog = await (await getInternalCatalog(page.request, `/restaurants/${grocery}`)).json();
  const product = refreshedCatalog.items.find((item) => item.title === "Organic Pears" && item.available !== false);
  expect(product).toBeTruthy();
  const adminLogin = await page.request.post("http://127.0.0.1:8001/api/auth/login", { data: batch12AdminCredentials() });
  expect(adminLogin.status()).toBe(200);
  const admin = await adminLogin.json();
  const partnerALogin = await page.request.post("http://127.0.0.1:8001/api/auth/login", { data: batch12PartnerCredentials("A") });
  expect(partnerALogin.status()).toBe(200);
  const partnerA = await partnerALogin.json();
  const partnerBLogin = await page.request.post("http://127.0.0.1:8001/api/auth/login", { data: batch12PartnerCredentials("B") });
  expect(partnerBLogin.status()).toBe(200);
  const partnerB = await partnerBLogin.json();
  const adminHeaders = { Authorization: `Bearer ${admin.access_token}` };
  const knownZones = await (await page.request.get("http://127.0.0.1:8001/api/operations/admin/delivery/zones", { headers: adminHeaders })).json();
  let postalCode;
  do { postalCode = String(590000 + Math.floor(Math.random() * 9000)); }
  while (knownZones.zones.some((entry) => entry.postal_codes.includes(postalCode)));
  const createdZone = await page.request.post("http://127.0.0.1:8001/api/operations/admin/delivery/zones", {
    headers: adminHeaders,
    data: { name: `Batch 12 isolated ${postalCode}`, postal_codes: [postalCode], is_active: true },
  });
  expect(createdZone.status()).toBe(201);
  const zone = await createdZone.json();
  const partnerAZone = await page.request.post(`http://127.0.0.1:8001/api/operations/admin/delivery/partners/${partnerA.user.id}/zones/${zone.id}`, { headers: adminHeaders });
  expect(partnerAZone.status()).toBe(201);
  await api.dispose();

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: customer.access_token, user: customer.user });
  await page.goto(`/restaurants/${grocery}`);
  await expect(page.getByRole("heading", { name: catalog.name })).toBeVisible();
  await page.goto(`/menu/${encodeURIComponent(product.id)}`);
  await page.getByRole("button", { name: "Add to cart" }).click();
  await page.getByRole("link", { name: /Cart/ }).click();
  await page.getByRole("button", { name: "Continue to checkout" }).click();
  await page.getByLabel("If an item is unavailable").selectOption("ask_customer");
  await page.getByRole("button", { name: "Place order" }).click();
  await page.getByLabel("Recipient name").fill("Failed Delivery Recipient");
  await page.getByLabel("Mobile number").fill("98765 43210");
  await page.getByLabel("House / building").fill("12 Failure Test House");
  await page.getByLabel("Street / locality").fill("Disposable Test Road");
  await page.getByLabel("City").fill("Hyderabad");
  await page.getByLabel("State").fill("Telangana");
  await page.getByLabel("PIN code").fill(postalCode);
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByRole("heading", { name: "Thank you for your order." })).toBeVisible({ timeout: 30000 });
  const orderId = page.url().split("/").at(-1);

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: store.access_token, user: store.user });
  await page.goto("/ops/restaurant");
  const restaurantOrder = page.getByRole("article").filter({ hasText: orderId });
  await restaurantOrder.getByRole("button", { name: "Start preparing" }).click();
  await restaurantOrder.getByRole("button", { name: "Ready for pickup" }).click();

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: partnerA.access_token, user: partnerA.user });
  await page.goto("/ops/delivery");
  const firstAssignment = page.getByRole("article").filter({ hasText: orderId });
  await firstAssignment.getByRole("button", { name: "Claim delivery" }).click();
  await firstAssignment.getByRole("button", { name: "Accept delivery" }).click();
  await firstAssignment.getByRole("button", { name: "Mark picked up" }).click();
  await firstAssignment.getByRole("button", { name: "Start delivery" }).click();
  const failureResponse = page.waitForResponse((response) =>
    response.url().includes(`/api/operations/delivery/orders/${encodeURIComponent(orderId)}/fail`) &&
    response.request().method() === "POST",
  );
  await firstAssignment.getByRole("button", { name: "Report failed delivery" }).click();
  expect((await failureResponse).status()).toBe(200);

  const failed = await page.request.get(`http://127.0.0.1:8001/api/orders/${encodeURIComponent(orderId)}`, {
    headers: { Authorization: `Bearer ${customer.access_token}` },
  });
  expect((await failed.json()).status).toBe("failed_delivery");
  const partnerBZone = await page.request.post(`http://127.0.0.1:8001/api/operations/admin/delivery/partners/${partnerB.user.id}/zones/${zone.id}`, { headers: adminHeaders });
  expect(partnerBZone.status()).toBe(201);
  const adminSession = { token: admin.access_token, user: admin.user };
  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, adminSession);
  await page.goto("/ops/admin/delivery-zones");
  const failedOrder = page.getByRole("article").filter({ hasText: orderId });
  await failedOrder.getByRole("button", { name: "Recover delivery" }).click();
  await expect(page.getByText(`Replacement delivery partner assigned for ${orderId}.`)).toBeVisible();

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: partnerB.access_token, user: partnerB.user });
  await page.goto("/ops/delivery");
  const replacementAssignment = page.getByRole("article").filter({ hasText: orderId });
  const claimReplacement = replacementAssignment.getByRole("button", { name: "Claim delivery" });
  if (await claimReplacement.isVisible().catch(() => false)) await claimReplacement.click();
  await replacementAssignment.getByRole("button", { name: "Accept delivery" }).click();
  await replacementAssignment.getByRole("button", { name: "Mark picked up" }).click();
  await replacementAssignment.getByRole("button", { name: "Start delivery" }).click();
  await replacementAssignment.getByRole("button", { name: "Request customer OTP" }).click();
  await expect(page.getByLabel("Delivery OTP")).toHaveValue(/^\d{6}$/);
  const completionResponse = page.waitForResponse((response) =>
    response.url().includes(`/api/operations/delivery/orders/${encodeURIComponent(orderId)}/complete`) &&
    response.request().method() === "POST",
  );
  await replacementAssignment.getByRole("button", { name: "Verify delivery" }).click();
  expect((await completionResponse).status()).toBe(200);

  const history = await page.request.get("http://127.0.0.1:8001/api/operations/delivery/history", {
    headers: { Authorization: `Bearer ${partnerB.access_token}` },
  });
  expect(history.status()).toBe(200);
  const recoveredOrder = (await history.json()).orders.find((entry) => entry.order_id === orderId);
  expect(recoveredOrder).toMatchObject({ status: "delivered", delivery_assignment_status: "delivered" });
  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: customer.access_token, user: customer.user });
  await page.goto(`/orders/${encodeURIComponent(orderId)}`);
  await expect(page.locator(".order-status-badge")).toContainText("delivered");
});
