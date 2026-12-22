import { spawnSync } from "node:child_process";
import { resolve } from "node:path";
import { randomUUID } from "node:crypto";
import process from "node:process";
import { expect, test } from "@playwright/test";

test.use({ screenshot: "off", video: "off", trace: "off" });

const frontendDirectory = process.cwd();
const backendDirectory = resolve(frontendDirectory, "..", "backend");
const python = resolve(backendDirectory, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const databaseSupport = resolve(backendDirectory, "scripts", "real_cart_e2e_db_support.py");
const address = {
  recipient_name: `Synthetic AI E2E Recipient ${randomUUID().slice(0, 8).toUpperCase()}`,
  phone: "9876543210",
  house_building: "12 AI Test House",
  street_locality: "Example AI Road",
  landmark: "Synthetic landmark",
  city: "Hyderabad",
  state: "Telangana",
  postal_code: "500001",
  delivery_instructions: "Leave with the synthetic test reception.",
};

function helper(payload) {
  const result = spawnSync(python, [databaseSupport], {
    cwd: backendDirectory,
    input: JSON.stringify(payload),
    encoding: "utf8",
    windowsHide: true,
  });
  try {
    const value = JSON.parse(result.stdout);
    if (result.status === 0 && value.ok === true) return value;
    throw new Error(
      typeof value.category === "string"
        ? `guarded helper rejected: ${value.category}`
        : "guarded helper rejected"
    );
  } catch (error) {
    if (error instanceof Error && error.message.startsWith("guarded helper rejected:")) {
      throw error;
    }
    throw new Error("The guarded local database helper did not complete the requested operation.");
  }
}

function designatedCredentials() {
  const code = [
    "import ast, json, pathlib",
    "module = ast.parse(pathlib.Path('scripts/provision_e2e_user.py').read_text(encoding='utf-8'))",
    "values = {target.id: ast.literal_eval(node.value) for node in module.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) for target in node.targets if isinstance(target, ast.Name)}",
    "print(json.dumps({'email': values['E2E_EMAIL'], 'password': values['E2E_PASSWORD']}))",
  ].join("\n");
  const result = spawnSync(python, ["-c", code], { cwd: backendDirectory, encoding: "utf8", windowsHide: true });
  if (result.status !== 0) throw new Error("The designated synthetic browser account is unavailable.");
  return JSON.parse(result.stdout);
}

test("real AI chat collects a private address, reviews and persists one PostgreSQL order", async ({ page }) => {
  test.setTimeout(300_000);
  const credentials = designatedCredentials();
  const pageErrors = [];
  const apiResults = [];
  const chatEventKinds = [];
  let reviewFromRealStream = null;
  let userId = null;
  let authSessionId = null;
  let orderId = null;
  let itemId = null;
  let idempotencyKey = null;
  let baseline = null;
  let testStarted = false;
  let cleanupError = null;
  let stage = "preflight";
  let verificationResult = null;

  page.on("response", async (response) => {
    const url = new URL(response.url());
    if (url.origin === "http://127.0.0.1:5173" && url.pathname.startsWith("/api/")) {
      apiResults.push(`${response.request().method()} ${url.pathname} ${response.status()}`);
    }
    if (url.pathname === "/api/chats/orders" && response.request().method() === "POST") {
      try {
        const body = await response.text();
        for (const line of body.split(/\r?\n/)) {
          if (!line.startsWith("data:")) continue;
          const text = line.slice(5).trim();
          if (!text || text === "[DONE]") continue;
          const event = JSON.parse(text);
          if (event.type === "delivery_address_review") reviewFromRealStream = event.review;
          chatEventKinds.push(event.type || "untyped");
          if (event.type === "error" && typeof event.content === "string") {
            const content = event.content.toLowerCase();
            chatEventKinds.push(content.includes("401") || content.includes("api key") ? "provider_auth_error" : content.includes("429") || content.includes("quota") ? "provider_quota_error" : content.includes("timeout") ? "provider_timeout" : "agent_error_sanitized");
          }
          if (event.type === "tool" && typeof event.content === "string") {
            const content = event.content.toLowerCase();
            if (content.includes("added") && content.includes("cart")) chatEventKinds.push("cart_tool_success");
            if (content.includes("delivery") && content.includes("secure")) chatEventKinds.push("address_tool_request");
          }
        }
      } catch { /* stream diagnostics never include message contents */ }
    }
  });
  page.on("pageerror", (error) => pageErrors.push(String(error.name || "Error")));

  try {
    const [backendHealth, menuHealth] = await Promise.all([
      page.request.get("http://127.0.0.1:8001/health"),
      page.request.get("http://127.0.0.1:8002/health"),
    ]);
    expect([backendHealth.status(), menuHealth.status()]).toEqual([200, 200]);
    const menuResponse = await page.request.get("http://127.0.0.1:8002/?subdomain=test");
    expect(menuResponse.status()).toBe(200);
    const menu = await menuResponse.json();
    const chosen = menu.items.find((item) =>
      item && item.available !== false && item.is_available !== false &&
      (!item.status || ["available", "active", "in stock", "in_stock"].includes(String(item.status).toLowerCase())) &&
      (!Array.isArray(item.variations) || item.variations.length === 0) && Number.isFinite(Number(item.base_price))
    );
    expect(Boolean(chosen)).toBe(true);
    itemId = String(chosen.id);

    const accountSnapshot = helper({ mode: "snapshot", designated_test_account: true, designated_test_account_email: "E2E_EMAIL" });
    userId = accountSnapshot.user_id;
    baseline = accountSnapshot.counts;
    expect(Number.isInteger(userId)).toBe(true);
    expect(baseline.user_cart_items).toBe(0);

    stage = "login";
    await page.goto("/restaurants/test");
    await page.getByLabel("Email address").fill(credentials.email);
    await page.getByLabel("Password", { exact: true }).fill(credentials.password);
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
    await expect.poll(() => page.evaluate(() => Boolean(localStorage.getItem("food_agent_access_token"))), { timeout: 20000 }).toBe(true);
    const identity = await page.evaluate(() => {
      const user = JSON.parse(localStorage.getItem("food_agent_user") || "null");
      const token = localStorage.getItem("food_agent_access_token");
      const claims = token ? JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))) : null;
      return { userId: user?.id ?? null, sessionId: claims?.sid ?? null };
    });
    authSessionId = identity.sessionId;
    expect(identity.userId).toBe(userId);
    await expect(page.locator(".authenticated-app")).toBeVisible();

    stage = "real authenticated cart API addition";
    testStarted = true;
    await page.goto("/assistant");
    const cartAddStatus = await page.evaluate(async ({ itemId, title, restaurantName }) => {
      const token = localStorage.getItem("food_agent_access_token");
      const sessionId = localStorage.getItem("food_agent_session");
      const response = await fetch("/api/chats/cart/add", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ session_id: sessionId, restaurant_name: restaurantName, subdomain: "test", item_id: itemId, title, quantity: 1 }),
      });
      return response.status;
    }, { itemId, title: chosen.title, restaurantName: menu.restaurant_name });
    expect(cartAddStatus).toBe(200);
    const persistedCart = helper({ mode: "snapshot", user_id: userId, cart_item_id: itemId });
    expect(persistedCart.cart_item_matches).toBe(true);
    expect(persistedCart.counts.user_cart_items).toBe(baseline.user_cart_items + 1);
    await page.goto("/cart");
    await expect(page.locator(".cart-page-item").filter({ hasText: chosen.title })).toBeVisible();

    stage = "conversational address collection";
    await page.goto("/assistant");
    await page.getByLabel("Message FoodAI").fill("I am ready to place my order.");
    await page.getByRole("button", { name: "Send message" }).click();
    const addressPanel = page.locator(".chat-address-panel");
    await expect(addressPanel).toBeVisible({ timeout: 45000 });
    for (const [label, value] of [
      ["Recipient name", address.recipient_name], ["Mobile number", address.phone],
      ["House or building", address.house_building], ["Street or locality", address.street_locality],
      ["Landmark (optional)", address.landmark], ["City", address.city],
      ["State", address.state], ["PIN code", address.postal_code],
      ["Delivery instructions (optional)", address.delivery_instructions],
    ]) await page.getByLabel(label).fill(value);
    await addressPanel.getByRole("button", { name: "Save delivery details" }).click();

    stage = "secure order review";
    const reviewPanel = page.locator(".chat-order-review");
    await expect(reviewPanel).toBeVisible({ timeout: 45000 });
    await expect.poll(() => Boolean(reviewFromRealStream), { timeout: 10000 }).toBe(true);
    const reviewMatches = await reviewPanel.evaluate((element, recipientName) => {
      const text = element.innerText;
      return text.includes(recipientName) && text.includes("9876543210") && text.includes("Hyderabad");
    }, address.recipient_name);
    expect(reviewMatches).toBe(true);

    const stateSnapshot = await page.evaluate(async () => {
      const sessionId = localStorage.getItem("food_agent_session");
      const token = localStorage.getItem("food_agent_access_token");
      const response = await fetch(`/api/chats/state?session_id=${encodeURIComponent(sessionId)}&restaurant_name=${encodeURIComponent("Test Restaurant")}&subdomain=test`, { headers: { Authorization: `Bearer ${token}` } });
      const data = await response.json();
      const values = data.values || data;
      return { orderId: values.orderId || null };
    });
    const orderPayload = {
      restaurant_name: reviewFromRealStream.restaurant_name,
      subdomain: reviewFromRealStream.subdomain,
      user_id: String(userId),
      items: reviewFromRealStream.items,
      delivery_address: reviewFromRealStream.delivery_address,
    };
    const identityForCleanup = helper({
      mode: "agent_checkout_identity",
      user_id: userId,
      previous_order_id: stateSnapshot.orderId,
      order_payload: orderPayload,
    });
    idempotencyKey = identityForCleanup.idempotency_key;
    expect(reviewFromRealStream.delivery_address.postal_code).toBe("500001");
    expect(reviewFromRealStream.items.length).toBeGreaterThan(0);

    stage = "explicit AI checkout confirmation";
    await reviewPanel.getByRole("button", { name: "Confirm and place order" }).click();
    await expect.poll(() => page.locator(".assistant-messages").innerText(), { timeout: 45000 })
      .toMatch(/Order .+ is confirmed and saved in My Orders/);
    const confirmationText = await page.locator(".assistant-messages").innerText();
    orderId = confirmationText.match(/Order ([A-Z0-9-]+) is confirmed/)?.[1] || null;
    expect(Boolean(orderId)).toBe(true);

    stage = "database and history verification";
    const expectedAddress = { ...address, phone: "+919876543210" };
    verificationResult = helper({ mode: "snapshot", user_id: userId, order_id: orderId, delivery_address: expectedAddress });
    const persisted = verificationResult;
    expect(persisted.delivery_address_matches).toBe(true);
    expect(persisted.counts.menu_orders).toBe(baseline.menu_orders + 1);
    expect(persisted.counts.order_history).toBe(baseline.order_history + 1);
    expect(persisted.counts.user_order_operations).toBe(baseline.user_order_operations + 1);

    await page.getByRole("link", { name: /My Orders/ }).click();
    const card = page.locator(".order-card").filter({ hasText: orderId });
    await expect(card).toBeVisible();
    const historyShowsAddress = await card.locator(".order-address-summary").evaluate((element) => element.innerText.includes("Hyderabad"));
    expect(historyShowsAddress).toBe(true);
    await card.getByRole("button", { name: "View details" }).click();
    const detailShowsAddress = await page.locator(".order-delivery-address").evaluate(
      (element, recipientName) => element.innerText.includes(recipientName) && element.innerText.includes("500001"),
      address.recipient_name
    );
    expect(detailShowsAddress).toBe(true);

    stage = "duplicate confirmation safety";
    await page.goto("/assistant");
    await page.getByLabel("Message FoodAI").fill("yes");
    await page.getByRole("button", { name: "Send message" }).click();
    await page.waitForTimeout(1200);
    const afterRetry = helper({ mode: "snapshot", user_id: userId }).counts;
    expect(afterRetry.menu_orders).toBe(persisted.counts.menu_orders);
    expect(afterRetry.order_history).toBe(persisted.counts.order_history);
    expect(pageErrors).toEqual([]);
    expect(apiResults.some((entry) => entry === "PATCH /api/chats/delivery-address 200")).toBe(true);
    expect(apiResults.filter((entry) => entry.startsWith("POST /api/chats/orders ")).length).toBeGreaterThanOrEqual(3);
  } catch (error) {
    const verification = verificationResult
      ? ` verification=${JSON.stringify({
          delivery_address_matches: verificationResult.delivery_address_matches,
          counts: verificationResult.counts,
        })}`
      : "";
    const failure = error instanceof Error ? `${error.name}: ${error.message}` : "unknown assertion failure";
    throw new Error(`Real AI ordering browser workflow failed at ${stage} (${failure}); chat event categories: ${chatEventKinds.join(",") || "none"}; API events: ${apiResults.join(",") || "none"}.${verification}`);
  } finally {
    if (authSessionId) {
      try {
        await page.evaluate(async () => {
          const token = localStorage.getItem("food_agent_access_token");
          if (token) await fetch("/api/auth/logout", { method: "POST", headers: { Authorization: `Bearer ${token}` } });
          const sessionId = localStorage.getItem("food_agent_session");
          if (sessionId) sessionStorage.removeItem(`food_agent_delivery_address:${sessionId}`);
          sessionStorage.removeItem(`food_agent_checkout_intent:${sessionId}`);
        });
      } catch { /* exact database cleanup below remains identity guarded */ }
    }
    if (testStarted && userId && itemId && baseline) {
      try {
        const cleanup = helper({
          mode: "cleanup",
          user_id: userId,
          item_id: itemId,
          idempotency_key: idempotencyKey || "agent-no-operation-created",
          order_id: orderId,
          session_id: authSessionId,
          user_carts_before: baseline.user_carts,
        });
        expect(cleanup.deleted_cart_items).toBeLessThanOrEqual(1);
        const finalCounts = helper({ mode: "snapshot", user_id: userId }).counts;
        expect(finalCounts).toEqual(baseline);
      } catch (error) {
        cleanupError =
          error instanceof Error && error.message
            ? error.message
            : "exact synthetic test cleanup was not verified";
      }
    }
  }

  if (cleanupError) throw new Error(`Real AI ordering browser cleanup failed (${cleanupError}).`);
  expect(apiResults.some((entry) => entry === "PATCH /api/chats/delivery-address 200")).toBe(true);
});
