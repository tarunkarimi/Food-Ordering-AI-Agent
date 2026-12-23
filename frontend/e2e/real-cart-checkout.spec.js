import { spawnSync } from "node:child_process";
import { resolve } from "node:path";
import { randomUUID } from "node:crypto";
import process from "node:process";
import { expect, test } from "@playwright/test";

test.use({ screenshot: "off", video: "off", trace: "off" });

const frontendDirectory = process.cwd();
const backendDirectory = resolve(frontendDirectory, "..", "backend");
const python = resolve(backendDirectory, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const dbSupport = resolve(backendDirectory, "scripts", "real_cart_e2e_db_support.py");
const testRestaurant = "test";
const deliveryAddress = {
  recipient_name: "Synthetic E2E Recipient", phone: "+919876543210",
  house_building: "12 Test House", street_locality: "Example Road",
  landmark: "Test landmark", city: "Hyderabad", state: "Telangana",
  postal_code: "500001", delivery_instructions: "Leave at the test reception.",
};

function readDesignatedTestCredentials() {
  const code = [
    "import ast, json, pathlib",
    "module = ast.parse(pathlib.Path('scripts/provision_e2e_user.py').read_text(encoding='utf-8'))",
    "values = {target.id: ast.literal_eval(node.value) for node in module.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) for target in node.targets if isinstance(target, ast.Name)}",
    "print(json.dumps({'email': values['BATCH12_CUSTOMER_EMAIL'], 'password': values['BATCH12_PASSWORD']}))",
  ].join("\n");
  const result = spawnSync(python, ["-c", code], {
    cwd: backendDirectory,
    encoding: "utf8",
    windowsHide: true,
  });
  if (result.status !== 0) {
    throw new Error("The designated local E2E credential source could not be read.");
  }
  try {
    const credentials = JSON.parse(result.stdout);
    if (typeof credentials.email !== "string" || typeof credentials.password !== "string") {
      throw new Error("Invalid credential structure.");
    }
    return credentials;
  } catch {
    throw new Error("The designated local E2E credential source is invalid.");
  }
}

function runDatabaseSupport(payload) {
  const result = spawnSync(python, [dbSupport], {
    cwd: backendDirectory,
    input: JSON.stringify(payload),
    encoding: "utf8",
    windowsHide: true,
  });
  let output;
  try {
    output = JSON.parse(result.stdout);
  } catch {
    const diagnostics = `${result.stdout || ""}\n${result.stderr || ""}`;
    const errorClass = diagnostics.match(/\b(?:PermissionError|OperationalError|ProgrammingError|ValidationError|ModuleNotFoundError|ImportError|ValueError|TypeError)\b/)?.[0] || "NoStructuredOutput";
    throw new Error(`The guarded local E2E database helper returned an invalid result (${errorClass};exit=${result.status ?? "spawn_error"}).`);
  }
  if (result.status !== 0 || output.ok !== true) {
    throw new Error(`The guarded local E2E database helper rejected the operation (${output.category || "unknown"}).`);
  }
  return output;
}

test("real browser cart, checkout, idempotency, history, cancellation, and exact cleanup", async ({ page }) => {
  // This full authenticated journey spans two live services and several
  // verified database snapshots. Allow cold Windows services time to settle.
  test.setTimeout(90_000);
  const credentials = readDesignatedTestCredentials();
  const requests = [];
  const apiStatuses = [];
  const nonProxyApiRequests = [];
  let loginStatus = null;
  let userId = null;
  let authSessionId = null;
  let baseline = null;
  let selectedItem = null;
  let selectedUnitPrice = null;
  let checkoutKey = randomUUID();
  let orderId = null;
  let testFailure = null;
  let logoutSucceeded = false;
  let logoutRequired = false;
  let cleanupFailure = null;
  let loginUiState = null;
  const pageErrors = [];
  let baselineProvesEmptyCart = false;
  let testCartMutationStarted = false;
  let stage = "preflight";

  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/") && url.origin !== "http://127.0.0.1:5173") {
      const target = url.hostname === "127.0.0.1" || url.hostname === "localhost"
        ? `loopback:${url.port}`
        : "external-origin";
      nonProxyApiRequests.push(`${request.method()} ${url.pathname} -> ${target}`);
    }
    if (url.origin !== "http://127.0.0.1:5173") return;
    if (url.pathname.startsWith("/api/chats/cart/") ||
        url.pathname === "/api/chats/state" ||
        url.pathname === "/api/cart/checkout" ||
        url.pathname.startsWith("/api/orders")) {
      const record = { method: request.method(), path: url.pathname };
      if (url.pathname === "/api/cart/checkout") {
        checkoutKey = request.headers()["idempotency-key"] || checkoutKey;
      }
      requests.push(record);
    }
  });
  page.on("response", (response) => {
    const pathname = new URL(response.url()).pathname;
    if (pathname.startsWith("/api/")) {
      apiStatuses.push({ method: response.request().method(), path: pathname, status: response.status() });
    }
    if (pathname === "/api/auth/login") {
      loginStatus = response.status();
    }
  });
  page.on("requestfailed", (request) => {
    const pathname = new URL(request.url()).pathname;
    if (pathname.startsWith("/api/")) {
      const failure = String(request.failure() || "").toLowerCase();
      const category = failure.includes("timed_out") || failure.includes("timeout")
        ? "timeout"
        : failure.includes("connection_refused")
          ? "connection_refused"
          : failure.includes("connection_reset")
            ? "connection_reset"
            : failure.includes("aborted")
              ? "aborted"
              : "transport_error";
      apiStatuses.push({ method: request.method(), path: pathname, status: category });
    }
  });
  page.on("pageerror", (error) => {
    const message = String(error.message || "")
      .split("\n", 1)[0]
      .replace(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi, "[email]")
      .replace(/\bBearer\s+\S+/gi, "Bearer [redacted]")
      .replace(/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b/g, "[token]")
      .replace(/https?:\/\/[^\s)]+/gi, "[url]")
      .slice(0, 180);
    const stack = String(error.stack || "");
    const sourceLocation = stack.match(/(?:App|CustomerPages|FoodCatalog)\.jsx(?:\?[^:\s]*)?:(\d+):(\d+)/);
    const location = stack
      .split("\n")
      .slice(1, 3)
      .join(";")
      .replace(/https?:\/\/[^\s)]+/gi, "[url]")
      .slice(0, 220);
    pageErrors.push(`${error.name || "Error"}${message ? `:${message}` : ""}${sourceLocation ? `@source:${sourceLocation[0].split("?")[0]}:${sourceLocation[1]}:${sourceLocation[2]}` : location ? `@${location}` : ""}`);
  });

  try {
    const serviceHealth = await Promise.all([
      page.request.get("http://127.0.0.1:8002/health"),
      page.request.get("http://127.0.0.1:8001/health"),
    ]);
    expect(serviceHealth.map((response) => response.status())).toEqual([200, 200]);

    const menuResponse = await page.request.get(`http://127.0.0.1:8002/?subdomain=${testRestaurant}`);
    expect(menuResponse.status()).toBe(200);
    const menuData = await menuResponse.json();
    expect(menuData.subdomain).toBe(testRestaurant);
    selectedItem = menuData.items.find((item) =>
      item && item.available !== false && item.is_available !== false &&
      (!item.status || ["available", "active", "in stock", "in_stock"].includes(String(item.status).trim().toLowerCase())) &&
      (!Array.isArray(item.variations) || item.variations.length === 0 ||
        Number.isFinite(Number(item.variations[0]?.price))) &&
      Number.isFinite(Number(item.base_price)) && Number(item.base_price) > 0
    );
    expect(selectedItem).toBeTruthy();

    stage = "baseline snapshot";
    const preLoginSnapshot = runDatabaseSupport({ mode: "snapshot", designated_test_account: true });
    userId = preLoginSnapshot.user_id;
    baseline = preLoginSnapshot.counts;
    expect(Number.isInteger(userId)).toBe(true);
    expect(baseline.user_cart_items).toBe(0);
    baselineProvesEmptyCart = true;

    stage = "login";
    await page.goto(`/restaurants/${encodeURIComponent(testRestaurant)}`);
    await expect(page.getByLabel("Email address")).toBeVisible();
    await page.getByLabel("Email address").fill(credentials.email);
    await page.getByLabel("Password", { exact: true }).fill(credentials.password);
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
    await expect.poll(() => page.evaluate(() => Boolean(localStorage.getItem("food_agent_access_token"))), { timeout: 20000 }).toBe(true);
    const authenticatedIdentity = await page.evaluate(() => {
      const user = JSON.parse(localStorage.getItem("food_agent_user") || "null");
      const token = localStorage.getItem("food_agent_access_token");
      const payload = token ? token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/") : "";
      const claims = payload ? JSON.parse(atob(payload)) : null;
      return { userId: user?.id ?? null, tokenUserId: Number(claims?.sub), sessionId: claims?.sid ?? null };
    });
    authSessionId = typeof authenticatedIdentity.sessionId === "string"
      ? authenticatedIdentity.sessionId
      : null;
    logoutRequired = Boolean(authSessionId);
    expect(authenticatedIdentity.userId).toBe(userId);
    expect(authenticatedIdentity.tokenUserId).toBe(userId);
    expect(authSessionId).toBeTruthy();
    try {
      await expect(page.locator(".authenticated-app")).toBeVisible();
    } catch (error) {
      loginUiState = await page.evaluate(() => ({
        authenticatedApp: Boolean(document.querySelector(".authenticated-app")),
        authScreen: Boolean(document.querySelector(".auth-screen")),
        loadingScreen: Boolean(document.querySelector(".auth-loading-screen")),
      }));
      throw error;
    }
    stage = "load restaurant menu";
    await page.goto(`/restaurants/${encodeURIComponent(testRestaurant)}`);
    await expect(page.locator(`[data-restaurant-subdomain="${testRestaurant}"]`)).toBeVisible();
    await expect(page.getByRole("heading", { name: menuData.restaurant_name })).toBeVisible();
    selectedItem = menuData.items.find((item) =>
      item && item.available !== false && item.is_available !== false &&
      (!item.status || ["available", "active", "in stock", "in_stock"].includes(String(item.status).trim().toLowerCase())) &&
      (!Array.isArray(item.variations) || item.variations.length === 0 ||
        Number.isFinite(Number(item.variations[0]?.price))) &&
      Number.isFinite(Number(item.base_price)) && Number(item.base_price) > 0
    );
    if (!selectedItem) throw new Error("No available API item matched the rendered real menu.");
    selectedUnitPrice = Number(selectedItem.variations?.[0]?.price ?? selectedItem.base_price);
    stage = "add item and mutate cart";
    testCartMutationStarted = true;
    await page.goto(`/menu/${encodeURIComponent(selectedItem.id)}`);
    await expect(page.getByRole("heading", { name: selectedItem.title })).toBeVisible();
    await page.getByRole("button", { name: "Add to cart" }).click();

    await page.getByRole("link", { name: /Cart/ }).click();
    let cartLine = page.locator(".cart-page-item").filter({ hasText: selectedItem.title });
    await expect(cartLine).toBeVisible();
    await expect(cartLine.locator(".cart-quantity-value")).toHaveText("1");
    await cartLine.getByRole("button", { name: `Increase quantity of ${selectedItem.title}` }).click();
    await expect(cartLine.locator(".cart-quantity-value")).toHaveText("2");
    await cartLine.getByRole("button", { name: `Decrease quantity of ${selectedItem.title}` }).click();
    await expect(cartLine.locator(".cart-quantity-value")).toHaveText("1");
    await page.getByRole("button", { name: "Clear cart" }).click();
    await expect(page.getByText("Your cart is empty", { exact: true })).toBeVisible();

    await page.goto(`/restaurants/${encodeURIComponent(testRestaurant)}`);
    stage = "add cart item for refresh persistence";
    await page.goto(`/menu/${encodeURIComponent(selectedItem.id)}`);
    await expect(page.getByRole("heading", { name: selectedItem.title })).toBeVisible();
    await page.getByRole("button", { name: "Add to cart" }).click();
    await page.getByRole("link", { name: /Cart/ }).click();
    await expect(page.locator(".cart-page-item").filter({ hasText: selectedItem.title })).toBeVisible();

    await page.reload();
    await expect(page.locator(`[data-restaurant-subdomain="${testRestaurant}"]`)).toHaveCount(0);
    cartLine = page.locator(".cart-page-item").filter({ hasText: selectedItem.title });
    await expect(cartLine).toBeVisible();
    await expect(cartLine.locator(".cart-quantity-value")).toHaveText("1");
    await expect(page.locator(".cart-subtotal-value")).toContainText(selectedUnitPrice.toFixed(2));

    stage = "checkout and order creation";
    await page.getByRole("button", { name: "Continue to checkout" }).click();
    await expect(page.getByRole("heading", { name: "Review your order" })).toBeVisible();
    await expect(page.getByText(selectedItem.title, { exact: false })).toBeVisible();
    await expect(page.locator(".cart-subtotal-value")).toContainText(selectedUnitPrice.toFixed(2));
    await page.getByRole("button", { name: "Place order" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Recipient name is required." })).toBeVisible();
    await page.getByLabel("Recipient name").fill(deliveryAddress.recipient_name);
    await page.getByLabel("Mobile number").fill("98765 43210");
    await page.getByLabel("House / building").fill(deliveryAddress.house_building);
    await page.getByLabel("Street / locality").fill(deliveryAddress.street_locality);
    await page.getByLabel("Landmark (optional)").fill(deliveryAddress.landmark);
    await page.getByLabel("City").fill(deliveryAddress.city);
    await page.getByLabel("State").fill(deliveryAddress.state);
    await page.getByLabel("PIN code").fill(deliveryAddress.postal_code);
    await page.getByLabel("Delivery instructions (optional)").fill(deliveryAddress.delivery_instructions);
    await expect(page.locator(".checkout-address-review")).toContainText(deliveryAddress.recipient_name);
    await expect(page.locator(".checkout-address-review")).toContainText(deliveryAddress.delivery_instructions);
    await page.getByLabel("Mobile number").fill("123");
    await page.getByLabel("PIN code").fill("000000");
    await page.getByRole("button", { name: "Place order" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Enter a valid 10-digit Indian mobile number." })).toBeVisible();
    await expect(page.getByRole("alert").filter({ hasText: "Enter a valid 6-digit Indian PIN code." })).toBeVisible();
    await page.getByLabel("Mobile number").fill("98765 43210");
    await page.getByLabel("PIN code").fill(deliveryAddress.postal_code);
    await page.getByRole("button", { name: "Place order" }).click();
    await expect(page.getByRole("heading", { name: "Thank you for your order." })).toBeVisible({ timeout: 30000 });
    orderId = (await page.locator(".order-detail-card .order-card-top strong").first().innerText()).trim();
    expect(orderId).toBeTruthy();
    await expect(page.locator(".order-status-badge")).toContainText("confirmed");
    await expect(page.locator(".order-detail-card").first()).toContainText(selectedItem.title);
    await expect(page.locator(".order-detail-card").first()).toContainText(selectedUnitPrice.toFixed(2));
    await expect(page.locator(".order-delivery-address")).toContainText(deliveryAddress.recipient_name);
    await expect(page.locator(".order-delivery-address")).toContainText(deliveryAddress.delivery_instructions);

    stage = "verify persisted checkout";
    const persistedAddress = runDatabaseSupport({ mode: "snapshot", user_id: userId, order_id: orderId, delivery_address: { ...deliveryAddress, phone: "+919876543210" } });
    expect(persistedAddress.delivery_address_matches).toBe(true);
    const afterCheckout = persistedAddress.counts;
    expect(afterCheckout.menu_orders).toBe(baseline.menu_orders + 1);
    expect(afterCheckout.menu_order_items).toBe(baseline.menu_order_items + 1);
    expect(afterCheckout.order_history).toBe(baseline.order_history + 1);
    expect(afterCheckout.user_order_history).toBe(baseline.user_order_history + 1);
    expect(afterCheckout.order_operations).toBeGreaterThan(baseline.order_operations);
    expect(afterCheckout.user_cart_items).toBe(0);

    stage = "idempotency replay";
    const replay = await page.evaluate(async ({ token, key, address }) => {
      const response = await fetch("/api/cart/checkout", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
          "Idempotency-Key": key,
        },
        body: JSON.stringify({ confirm: true, delivery_address: address }),
      });
      const body = await response.json();
      return { status: response.status, orderId: body.order_id, success: body.success };
    }, {
      token: await page.evaluate(() => localStorage.getItem("food_agent_access_token")),
      key: checkoutKey,
      address: { ...deliveryAddress, phone: "+919876543210" },
    });
    expect(replay.status).toBe(200);
    expect(replay.success).toBe(true);
    expect(replay.orderId).toBe(orderId);
    const afterReplay = runDatabaseSupport({ mode: "snapshot", user_id: userId }).counts;
    expect(afterReplay.menu_orders).toBe(afterCheckout.menu_orders);
    expect(afterReplay.order_history).toBe(afterCheckout.order_history);

    const changedAddressReplay = await page.evaluate(async ({ token, key, address }) => {
      const response = await fetch("/api/cart/checkout", {
        method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, "Idempotency-Key": key },
        body: JSON.stringify({ confirm: true, delivery_address: address }),
      });
      return response.status;
    }, {
      token: await page.evaluate(() => localStorage.getItem("food_agent_access_token")),
      key: checkoutKey,
      address: { ...deliveryAddress, phone: "+919876543210", city: "Secunderabad" },
    });
    expect(changedAddressReplay).toBe(409);

    stage = "order history, detail, cancellation";
    await page.getByRole("button", { name: "View my orders" }).click();
    await expect(page.getByRole("button", { name: orderId })).toBeVisible();
    await page.getByRole("button", { name: orderId }).click();
    await expect(page.getByRole("heading", { name: "Thank you for your order." })).toBeVisible();
    await expect(page.locator(".order-delivery-address")).toContainText("Synthetic E2E Recipient");
    await expect(page.locator(".order-delivery-address")).toContainText("Hyderabad");
    await page.getByRole("button", { name: "Cancel order" }).click();
    await expect(page.locator(".order-status-badge")).toContainText("cancelled", { timeout: 20000 });
    const afterCancellation = runDatabaseSupport({ mode: "snapshot", user_id: userId }).counts;
    expect(afterCancellation.menu_orders).toBe(afterCheckout.menu_orders);
    expect(afterCancellation.order_history).toBe(afterCheckout.order_history);

    await page.getByRole("link", { name: /Cart/ }).click();
    await expect(page.getByText("Your cart is empty", { exact: true })).toBeVisible();
  } catch (error) {
    const location = String(error?.stack || "").match(/real-cart-checkout\.spec\.js:\d+:\d+/)?.[0];
    const assertion = String(error?.message || error?.name || "Error")
      .split("\n", 1)[0]
      .replace(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi, "[email]")
      .replace(/\bBearer\s+\S+/gi, "Bearer [redacted]")
      .replace(/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b/g, "[token]")
      .replace(/https?:\/\/[^\s)]+/gi, "[url]")
      .slice(0, 220);
    const expectedText = String(error?.message || "").match(/Expected substring:\s*([^\r\n]+)/)?.[1]?.slice(0, 100) || "unavailable";
    const statusSummary = apiStatuses.map(({ method, path, status }) => `${method} ${path}=${status}`).join(",");
    const uiSummary = loginUiState
      ? `;login_ui=${Object.entries(loginUiState).map(([name, visible]) => `${name}:${visible}`).join(",")};page_errors=${pageErrors.join("|") || "none"}`
      : "";
    let itemSummary = "";
    if (selectedItem) {
      try {
        const rendered = await page.locator(".order-detail-card").first().innerText();
        const itemLines = rendered.split(/\r?\n/).map((line) => line.trim()).filter((line) => /\d+\s*[×x]/i.test(line));
        itemSummary = `;item_expected=${String(selectedItem.title).slice(0, 100)};price_expected=${selectedUnitPrice?.toFixed(2) || "none"};matcher_expected=${expectedText};item_rendered=${itemLines.join("|").slice(0, 140) || "none"}`;
      } catch { itemSummary = ";item_rendered=unavailable"; }
    }
    testFailure = `${stage};${location || error?.name || "Error"};assertion=${assertion};login_status=${loginStatus ?? "no_response"};api=${statusSummary || "none"}${itemSummary}${uiSummary}`;
  } finally {
    if (authSessionId) {
      try {
        const logoutStatus = await page.evaluate(async () => {
          const token = localStorage.getItem("food_agent_access_token");
          if (!token) return 0;
          const response = await fetch("/api/auth/logout", {
            method: "POST",
            headers: { Authorization: `Bearer ${token}` },
          });
          return response.status;
        });
        logoutSucceeded = logoutStatus === 200;
      } catch {
        logoutSucceeded = false;
      }
    } else {
      logoutSucceeded = true;
    }
    if (userId && selectedItem && baselineProvesEmptyCart && (testCartMutationStarted || authSessionId)) {
      try {
        const cleanup = runDatabaseSupport({
          mode: "cleanup",
          user_id: userId,
          item_id: String(selectedItem.id),
          idempotency_key: checkoutKey,
          order_id: orderId,
          session_id: authSessionId,
          user_carts_before: baseline.user_carts,
        });
        expect(cleanup.deleted_cart_items).toBeLessThanOrEqual(1);
        expect(cleanup.deleted_orders).toBeLessThanOrEqual(1);
        const finalCounts = runDatabaseSupport({ mode: "snapshot", user_id: userId }).counts;
        if (baseline) {
          expect(finalCounts).toEqual(baseline);
        }
      } catch (error) {
        cleanupFailure = error?.message || "CleanupFailure";
      }
    }
  }

  if (logoutRequired && !logoutSucceeded) testFailure ||= "LogoutFailure";
  if (testFailure || cleanupFailure) throw new Error(`Real cart and checkout browser flow failed (${testFailure || "none"}); cleanup=${cleanupFailure || "ok"}.`);
  expect(requests.some((request) => request.method === "POST" && request.path === "/api/chats/cart/add")).toBe(true);
  expect(requests.some((request) => request.method === "POST" && request.path === "/api/chats/cart/remove")).toBe(true);
  expect(requests.some((request) => request.method === "POST" && request.path === "/api/chats/cart/clear")).toBe(true);
  expect(requests.some((request) => request.method === "GET" && request.path === "/api/chats/state")).toBe(true);
  expect(requests.some((request) => request.method === "POST" && request.path === "/api/cart/checkout")).toBe(true);
  expect(requests.some((request) => request.method === "GET" && request.path === "/api/orders")).toBe(true);
  expect(nonProxyApiRequests).toEqual([]);
});
