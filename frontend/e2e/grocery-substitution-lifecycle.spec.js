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
const dbHelper = resolve(backendDirectory, "scripts", "grocery_substitution_e2e_db_support.py");
const grocery = "grocery-027eb3c8dc";

function credentials(name) {
  const source = [
    "import ast,json,pathlib",
    "m=ast.parse(pathlib.Path('scripts/provision_e2e_user.py').read_text())",
    "v={t.id:ast.literal_eval(n.value) for n in m.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Constant) for t in n.targets if isinstance(t,ast.Name)}",
    `print(json.dumps({'email':v['${name}_EMAIL'],'password':v['BATCH12_PASSWORD']}))`,
  ].join("\n");
  const result = spawnSync(python, ["-c", source], { cwd: backendDirectory, encoding: "utf8", windowsHide: true });
  if (result.status !== 0) throw new Error("Isolated grocery browser identity is unavailable.");
  return JSON.parse(result.stdout);
}

function database(payload) {
  const result = spawnSync(python, [dbHelper], {
    cwd: backendDirectory,
    input: JSON.stringify(payload),
    encoding: "utf8",
    windowsHide: true,
    env: process.env,
  });
  const data = JSON.parse(result.stdout || "{}");
  if (result.status !== 0 || data.ok === false) throw new Error(`Grocery database fixture rejected (${data.category || result.status}).`);
  return data;
}

async function login(api, accountName) {
  const response = await api.post("/api/auth/login", { data: credentials(accountName) });
  expect(response.status()).toBe(200);
  return response.json();
}

async function ensureStock(api, storeToken, catalog) {
  const response = await api.get(`/api/partner/restaurants/${grocery}/inventory`, {
    headers: { Authorization: `Bearer ${storeToken}` },
  });
  expect(response.status()).toBe(200);
  const stock = (await response.json()).inventory;
  for (const title of ["Organic Pears", "Organic Apples"]) {
    const product = catalog.items.find((item) => item.title === title);
    expect(product).toBeTruthy();
    const row = stock.find((item) => String(item.item_id) === String(product.id));
    const quantity = Number(row?.stock_quantity || 0);
    if (quantity < 5) {
      const adjusted = await api.post(`/api/partner/restaurants/${grocery}/inventory/${encodeURIComponent(product.id)}/adjust`, {
        headers: { Authorization: `Bearer ${storeToken}` },
        data: { delta: 5 - quantity, reason: "Batch 12 isolated substitution fixture stock" },
      });
      expect(adjusted.status()).toBe(200);
    }
  }
}

async function createProposedOrder(page, api, customer, store) {
  await enableInternalCatalogForPage(page);
  const catalogResponse = await getInternalCatalog(page.request, `/restaurants/${grocery}`);
  expect(catalogResponse.status()).toBe(200);
  const catalog = await catalogResponse.json();
  await ensureStock(api, store.access_token, catalog);
  const original = catalog.items.find((item) => item.title === "Organic Pears");
  const replacement = catalog.items.find((item) => item.title === "Organic Apples");
  expect(original).toBeTruthy();
  expect(replacement).toBeTruthy();

  await api.delete("/api/cart", { headers: { Authorization: `Bearer ${customer.access_token}` } });
  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: customer.access_token, user: customer.user });
  await page.goto(`/restaurants/${grocery}`);
  await expect(page.getByRole("heading", { name: catalog.name })).toBeVisible();
  await page.goto(`/menu/${encodeURIComponent(original.id)}`);
  await page.getByRole("button", { name: "Add to cart" }).click();
  await page.getByRole("link", { name: /Cart/ }).click();
  await page.getByRole("button", { name: "Continue to checkout" }).click();
  await page.getByLabel("If an item is unavailable").selectOption("ask_customer");
  await page.getByRole("button", { name: "Place order" }).click();
  await page.getByLabel("Recipient name").fill("Substitution Test Recipient");
  await page.getByLabel("Mobile number").fill("98765 43210");
  await page.getByLabel("House / building").fill("12 Substitution Test House");
  await page.getByLabel("Street / locality").fill("Disposable Test Road");
  await page.getByLabel("City").fill("Hyderabad");
  await page.getByLabel("State").fill("Telangana");
  await page.getByLabel("PIN code").fill("500001");
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByRole("heading", { name: "Thank you for your order." })).toBeVisible({ timeout: 30000 });
  const orderId = page.url().split("/").at(-1);
  const initialResponse = await page.request.get(`http://127.0.0.1:8001/api/orders/${encodeURIComponent(orderId)}`, {
    headers: { Authorization: `Bearer ${customer.access_token}` },
  });
  expect(initialResponse.status()).toBe(200);
  const initialOrder = await initialResponse.json();

  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: store.access_token, user: store.user });
  await page.goto("/ops/restaurant");
  const orderCard = page.getByRole("article").filter({ hasText: orderId });
  await expect(orderCard).toBeVisible();
  await orderCard.getByLabel(`Replacement for ${original.title}`).selectOption(String(replacement.id));
  const proposalResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname.includes(`/orders/${encodeURIComponent(orderId)}/substitutions/`) &&
    new URL(response.url()).pathname.endsWith("/propose") && response.request().method() === "POST",
  );
  await orderCard.getByRole("button", { name: "Propose" }).click();
  expect((await proposalResponse).status()).toBe(200);
  const proposalList = await expect.poll(async () => {
    const response = await page.request.get(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/substitutions`, {
      headers: { Authorization: `Bearer ${customer.access_token}` },
    });
    if (response.status() !== 200) return null;
    return (await response.json()).items[0];
  }).toMatchObject({ substitution_status: "proposed" });
  void proposalList;
  const response = await page.request.get(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/substitutions`, {
    headers: { Authorization: `Bearer ${customer.access_token}` },
  });
  const proposal = (await response.json()).items[0];
  return { orderId, proposal, initialOrder, customer, original, replacement };
}

async function startJourney(page, api) {
  const customer = await login(api, "BATCH12_CUSTOMER");
  const store = await login(api, "BATCH12_STORE");
  return createProposedOrder(page, api, customer, store);
}

async function customerDecisionPage(page, orderId, customer) {
  await page.addInitScript(({ token, user }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, { token: customer.access_token, user: customer.user });
  await page.goto(`/orders/${encodeURIComponent(orderId)}`);
  await expect(page.getByRole("button", { name: "Reject" })).toBeVisible();
}

test("grocery customer rejects a store substitution without stock or price changes and replays safely", async ({ page }) => {
  test.setTimeout(120000);
  const api = await request.newContext({ baseURL: "http://127.0.0.1:8001" });
  const { orderId, proposal, initialOrder, customer, original } = await startJourney(page, api);
  const identity = { order_id: orderId, item_id: proposal.order_item_id, user_id: customer.user.id };
  const before = database({ mode: "snapshot", ...identity });
  await customerDecisionPage(page, orderId, customer);
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByText("rejected", { exact: true })).toBeVisible();

  const key = `customer-sub:${orderId}:${proposal.order_item_id}:reject`;
  const replay = await page.request.post(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/substitutions/${proposal.order_item_id}/decision`, {
    headers: { Authorization: `Bearer ${customer.access_token}`, "Idempotency-Key": key }, data: { approved: false },
  });
  expect(replay.status()).toBe(200);
  const conflict = await page.request.post(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/substitutions/${proposal.order_item_id}/decision`, {
    headers: { Authorization: `Bearer ${customer.access_token}`, "Idempotency-Key": key }, data: { approved: true },
  });
  expect(conflict.status()).toBe(409);

  const after = database({ mode: "snapshot", ...identity });
  expect(after.item).toMatchObject({ substitution_status: "rejected", item_id: original.id });
  expect(after.order).toMatchObject({ subtotal: before.order.subtotal, final_total: before.order.final_total });
  expect(Number(after.order.subtotal)).toBe(Number(initialOrder.subtotal));
  expect(after.inventory).toEqual(before.inventory);
  expect(after.events.filter((event) => event.action === "decision")).toHaveLength(1);
  await api.dispose();
});

test("grocery proposal expiry is persisted once and retries leave inventory and price unchanged", async ({ page }) => {
  test.setTimeout(120000);
  const api = await request.newContext({ baseURL: "http://127.0.0.1:8001" });
  const { orderId, proposal, customer, original } = await startJourney(page, api);
  const identity = { order_id: orderId, item_id: proposal.order_item_id, user_id: customer.user.id };
  const before = database({ mode: "snapshot", ...identity });
  expect(before.item.substitution_status).toBe("proposed");
  database({ mode: "expire", ...identity });

  await customerDecisionPage(page, orderId, customer);
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByRole("alert")).toContainText("expired");
  const key = `customer-sub:${orderId}:${proposal.order_item_id}:reject`;
  for (const retryKey of [key, `${key}:alternate`]) {
    const retry = await page.request.post(`http://127.0.0.1:8001/api/operations/orders/${encodeURIComponent(orderId)}/substitutions/${proposal.order_item_id}/decision`, {
      headers: { Authorization: `Bearer ${customer.access_token}`, "Idempotency-Key": retryKey }, data: { approved: false },
    });
    expect(retry.status()).toBe(409);
  }

  const after = database({ mode: "snapshot", ...identity });
  expect(after.item).toMatchObject({ substitution_status: "unavailable", item_id: original.id });
  expect(after.order).toMatchObject({ subtotal: before.order.subtotal, final_total: before.order.final_total });
  expect(after.inventory).toEqual(before.inventory);
  expect(after.events.filter((event) => event.action === "expiry")).toHaveLength(1);
  expect(after.events.filter((event) => event.action === "decision")).toHaveLength(0);
  await api.dispose();
});
