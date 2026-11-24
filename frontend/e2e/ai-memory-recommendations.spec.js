import { test, expect } from "@playwright/test";

const ACCESS_TOKEN_KEY = "food_agent_access_token";
const USER_KEY = "food_agent_user";
const SESSION_KEY = "food_agent_session";
const TEST_TOKEN = "playwright-ai-memory-token";
const TEST_SESSION_ID = "ai-memory-recommendations-session";
const TEST_USER = {
  id: 999003,
  email: "ai-memory-smoke@example.test",
  phone: null,
};

const POSITIVE_PREFERENCE = "I like spicy chicken.";
const RECOMMENDATION_REQUEST = "What food do you recommend for me?";
const NEGATIVE_PREFERENCE = "I don't like paneer.";
const SECOND_RECOMMENDATION_REQUEST = "What else do you recommend for me?";

const POSITIVE_CONFIRMATION = "I’ll remember that you like spicy chicken.";
const POSITIVE_RECOMMENDATION =
  "Based on what you like, try Spicy Chicken Tikka.";
const NEGATIVE_CONFIRMATION = "Understood. I’ll remember that you dislike paneer.";
const NEGATIVE_RECOMMENDATION =
  "Try Chili Chicken, a spicy chicken option that fits your preference.";

function sseResponse(content) {
  return [
    `data: ${JSON.stringify({ type: "assistant", content })}`,
    "",
    "data: [DONE]",
    "",
  ].join("\n");
}

test("authenticated chat remembers food preferences and personalizes recommendations", async ({
  page,
}) => {
  // This Node-side state intentionally outlives page.reload() and models a
  // server persistence boundary without calling the real backend or database.
  const mockPersistence = {
    preferences: {
      positive: null,
      negative: null,
    },
  };
  const intercepted = new Set();
  const chatRequests = [];
  const stateSessions = [];
  const unexpectedRequests = [];
  const forbiddenRequests = [];

  await page.addInitScript(
    ({ tokenKey, userKey, sessionKey, token, user, sessionId }) => {
      localStorage.setItem(tokenKey, token);
      localStorage.setItem(userKey, JSON.stringify(user));
      localStorage.setItem(sessionKey, sessionId);
    },
    {
      tokenKey: ACCESS_TOKEN_KEY,
      userKey: USER_KEY,
      sessionKey: SESSION_KEY,
      token: TEST_TOKEN,
      user: TEST_USER,
      sessionId: TEST_SESSION_ID,
    },
  );

  // Intercept every request: fulfill this spec's fixtures, permit Vite's local
  // assets, and block every unexpected API or cross-origin request.
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const pathname = url.pathname;
    const method = request.method();

    if (pathname === "/api/auth/me" && method === "GET") {
      intercepted.add("auth");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(TEST_USER),
      });
      return;
    }

    if (
      url.searchParams.get("subdomain") === "test" &&
      !pathname.startsWith("/api/")
    ) {
      intercepted.add("menu");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          restaurant_name: "Memory Test Kitchen",
          subdomain: "test",
          items: [
            {
              id: "spicy-chicken-tikka",
              title: "Spicy Chicken Tikka",
              description: "A spicy chicken dish.",
              base_price: 12,
            },
            {
              id: "chili-chicken",
              title: "Chili Chicken",
              description: "A spicy chicken dish without paneer.",
              base_price: 11,
            },
          ],
        }),
      });
      return;
    }

    if (pathname === "/api/chats/state" && method === "GET") {
      intercepted.add("chat-state");
      stateSessions.push(url.searchParams.get("session_id"));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ cart: { items: [] } }),
      });
      return;
    }

    if (pathname === "/api/chats/orders" && method === "POST") {
      intercepted.add("chat");
      const authorization = request.headers().authorization;
      const body = request.postDataJSON();

      chatRequests.push({ authorization, ...body });

      if (
        body.session_id !== TEST_SESSION_ID ||
        body.restaurant_name !== "Memory Test Kitchen" ||
        body.subdomain !== "test"
      ) {
        unexpectedRequests.push(`${method} ${pathname} (invalid chat context)`);
        await route.fulfill({
          status: 400,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Unexpected chat context." }),
        });
        return;
      }

      let responseText;

      switch (body.user_message) {
        case POSITIVE_PREFERENCE:
          mockPersistence.preferences.positive = POSITIVE_PREFERENCE;
          responseText = POSITIVE_CONFIRMATION;
          break;
        case RECOMMENDATION_REQUEST:
          responseText = mockPersistence.preferences.positive
            ? POSITIVE_RECOMMENDATION
            : "I don’t have a saved preference yet.";
          break;
        case NEGATIVE_PREFERENCE:
          mockPersistence.preferences.negative = NEGATIVE_PREFERENCE;
          responseText = NEGATIVE_CONFIRMATION;
          break;
        case SECOND_RECOMMENDATION_REQUEST:
          responseText =
            mockPersistence.preferences.positive &&
            mockPersistence.preferences.negative
              ? NEGATIVE_RECOMMENDATION
              : "I need your saved food preferences before recommending a dish.";
          break;
        default:
          unexpectedRequests.push(`${method} ${pathname} (unexpected message)`);
          responseText = "Unexpected chat request.";
      }

      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        headers: { "Cache-Control": "no-cache" },
        body: sseResponse(responseText),
      });
      return;
    }

    if (pathname.startsWith("/api/")) {
      unexpectedRequests.push(`${method} ${pathname}`);
      if (/^\/api\/(?:cart\/checkout|orders(?:\/|$)|payments?(?:\/|$)|checkout(?:\/|$)|email(?:\/|$)|sms(?:\/|$)|fulfillment(?:\/|$))/i.test(pathname)) {
        forbiddenRequests.push(`${method} ${pathname}`);
      }
      await route.abort("blockedbyclient");
      return;
    }

    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }

    unexpectedRequests.push(`${method} ${url.origin}${pathname}`);
    await route.abort("blockedbyclient");
  });

  await page.goto("/");

  await expect(page.getByText(TEST_USER.email, { exact: true })).toBeVisible();
  await expect(
    page.getByText("Memory Test Kitchen", { exact: true }),
  ).toBeVisible();
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "FoodAI" }).click();

  const chatInput = page.getByRole("textbox", { name: "Message FoodAI" });
  const sendButton = page.getByRole("button", { name: "Send message" });

  await chatInput.fill(POSITIVE_PREFERENCE);
  await sendButton.click();
  await expect(
    page.getByText(POSITIVE_CONFIRMATION, { exact: true }),
  ).toBeVisible();
  expect(mockPersistence.preferences.positive).toBe(POSITIVE_PREFERENCE);

  await page.reload();

  await expect(page.getByText(TEST_USER.email, { exact: true })).toBeVisible();
  await expect(
    page.getByText("Memory Test Kitchen", { exact: true }),
  ).toBeVisible();
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "FoodAI" }).click();
  expect(
    await page.evaluate((key) => localStorage.getItem(key), SESSION_KEY),
  ).toBe(TEST_SESSION_ID);
  expect(mockPersistence.preferences).toEqual({
    positive: POSITIVE_PREFERENCE,
    negative: null,
  });

  await chatInput.fill(RECOMMENDATION_REQUEST);
  await sendButton.click();
  await expect(
    page.getByText(POSITIVE_RECOMMENDATION, { exact: true }),
  ).toBeVisible();

  await chatInput.fill(NEGATIVE_PREFERENCE);
  await sendButton.click();
  await expect(
    page.getByText(NEGATIVE_CONFIRMATION, { exact: true }),
  ).toBeVisible();
  expect(mockPersistence.preferences.negative).toBe(NEGATIVE_PREFERENCE);

  await chatInput.fill(SECOND_RECOMMENDATION_REQUEST);
  await sendButton.click();
  const alternativeRecommendation = page.getByText(
    NEGATIVE_RECOMMENDATION,
    { exact: true },
  );
  await expect(alternativeRecommendation).toBeVisible();
  await expect(alternativeRecommendation).not.toContainText(/paneer/i);

  expect([...intercepted].sort()).toEqual([
    "auth",
    "chat",
    "chat-state",
    "menu",
  ]);
  expect(chatRequests.map(({ user_message }) => user_message)).toEqual([
    POSITIVE_PREFERENCE,
    RECOMMENDATION_REQUEST,
    NEGATIVE_PREFERENCE,
    SECOND_RECOMMENDATION_REQUEST,
  ]);
  expect(
    chatRequests.every(
      (request) =>
        request.authorization === `Bearer ${TEST_TOKEN}` &&
        request.session_id === TEST_SESSION_ID &&
        request.restaurant_name === "Memory Test Kitchen" &&
        request.subdomain === "test",
    ),
  ).toBe(true);
  expect(stateSessions.length).toBeGreaterThan(0);
  expect(stateSessions.every((sessionId) => sessionId === TEST_SESSION_ID)).toBe(
    true,
  );
  expect(mockPersistence.preferences).toEqual({
    positive: POSITIVE_PREFERENCE,
    negative: NEGATIVE_PREFERENCE,
  });
  expect(forbiddenRequests).toEqual([]);
  expect(unexpectedRequests).toEqual([]);
});
