import { expect, test } from "@playwright/test";

const USER = { id: 993305, email: "ai-cart-sync@example.test", phone: null };
const TOKEN = "synthetic-ai-cart-sync-token";
const SESSION_ID = "ai-cart-sync-session";
const ITEM = {
  id: "ai-sync-burger",
  title: "Chicken Burger",
  description: "Synthetic menu item for AI cart synchronization.",
  category: "Burgers",
  base_price: 10,
  variations: [],
};

function sse(content) {
  return `data: ${JSON.stringify({ type: "AIMessage", content })}\n\ndata: [DONE]\n\n`;
}

test("AI cart changes refresh from backend state and match the customer cart", async ({ page }) => {
  const cart = new Map();
  const unexpected = [];
  const chatRequests = [];
  let stateReads = 0;

  await page.addInitScript(({ user, token, sessionId }) => {
    localStorage.setItem("food_agent_access_token", token);
    localStorage.setItem("food_agent_user", JSON.stringify(user));
    localStorage.setItem("food_agent_session", sessionId);
  }, { user: USER, token: TOKEN, sessionId: SESSION_ID });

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
    if (path === "/menu-api/" && method === "GET") {
      await route.fulfill({ json: { restaurant_name: "AI Cart Kitchen", subdomain: "test", items: [ITEM] } });
      return;
    }
    if (path === "/api/chats/state" && method === "GET") {
      stateReads += 1;
      await route.fulfill({
        json: {
          cart: {
            items: [...cart.values()].map((item) => ({
              item_id: item.item_id,
              title: item.title,
              units: [{ key: `${item.item_id}|no_variant`, quantity: item.quantity, base_price: item.base_price, variation: null }],
            })),
          },
        },
      });
      return;
    }
    if (path === "/api/chats/orders" && method === "POST") {
      const body = request.postDataJSON();
      expect(request.headers().authorization).toBe(`Bearer ${TOKEN}`);
      expect(body.session_id).toBe(SESSION_ID);
      expect(body.restaurant_name).toBe("AI Cart Kitchen");
      expect(body.subdomain).toBe("test");
      chatRequests.push(body.user_message);

      let response;
      if (body.user_message === "Add two chicken burgers.") {
        cart.set(ITEM.id, { item_id: ITEM.id, title: ITEM.title, quantity: 2, base_price: ITEM.base_price });
        response = "Added two Chicken Burgers to your cart.";
      } else if (body.user_message === "Make that three.") {
        const existing = cart.get(ITEM.id);
        if (existing) cart.set(ITEM.id, { ...existing, quantity: 3 });
        response = "Your cart now contains three Chicken Burgers.";
      } else {
        const existing = cart.get(ITEM.id);
        response = existing
          ? `Your cart has ${existing.quantity} Chicken Burgers at ₹${existing.base_price} each.`
          : "Your cart is empty.";
      }
      await route.fulfill({ status: 200, contentType: "text/event-stream", body: sse(response) });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      unexpected.push(`${method} ${path}`);
      await route.fulfill({ status: 501, json: { detail: "Unexpected isolated request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    unexpected.push(`${method} ${url.origin}${path}`);
    await route.abort("blockedbyclient");
  });

  await page.goto("/assistant");
  const input = page.getByRole("textbox", { name: "Message FoodAI" });
  const send = page.getByRole("button", { name: "Send message" });

  await input.fill("Add two chicken burgers.");
  await send.click();
  await expect(page.getByText("Added two Chicken Burgers to your cart.", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /Cart, 2 items/ })).toBeVisible();

  await input.fill("Make that three.");
  await send.click();
  await expect(page.getByText("Your cart now contains three Chicken Burgers.", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /Cart, 3 items/ })).toBeVisible();

  await input.fill("What is in my cart?");
  await send.click();
  await expect(page.getByText("Your cart has 3 Chicken Burgers at ₹10 each.", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: /Cart, 3 items/ }).click();
  const line = page.locator(".cart-page-item").filter({ hasText: ITEM.title });
  await expect(line).toBeVisible();
  await expect(line.locator(".cart-quantity-value")).toHaveText("3");
  await expect(page.locator(".cart-subtotal-value")).toContainText("30.00");

  expect(chatRequests).toEqual(["Add two chicken burgers.", "Make that three.", "What is in my cart?"]);
  expect(stateReads).toBeGreaterThanOrEqual(4);
  expect([...cart.values()]).toEqual([{ item_id: ITEM.id, title: ITEM.title, quantity: 3, base_price: 10 }]);
  expect(unexpected).toEqual([]);
});
