import { expect, test } from "@playwright/test";

const USER = { id: 991242, email: "customer-ops@example.test", phone: null };

test("customer notification history, preferences, and support requests use authenticated APIs", async ({ page }) => {
  const state = {
    preferences: { in_app_enabled: true, email_enabled: false, sms_enabled: false },
    notifications: [{ id: "notice-1", event_type: "delivered", title: "Order delivered", body: "Order OPS-1 was marked delivered.", created_at: "2026-12-01T10:00:00Z", is_read: false }],
    requests: [],
    writes: [],
  };
  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "customer-ops-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, USER);
  await page.route("**/*", async (route) => {
    const request = route.request(); const url = new URL(request.url()); const path = url.pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: USER });
    if (path === "/api/chats/state") return route.fulfill({ json: { cart: { items: [] } } });
    if (path === "/menu-api/") return route.fulfill({ json: { restaurant_name: "Test Restaurant", subdomain: "test", items: [] } });
    if (path === "/api/notifications/preferences" && request.method() === "GET") return route.fulfill({ json: { preferences: state.preferences } });
    if (path === "/api/notifications/preferences" && request.method() === "PUT") {
      state.preferences = request.postDataJSON(); state.writes.push("preferences"); return route.fulfill({ json: { preferences: state.preferences } });
    }
    if (path === "/api/notifications" && request.method() === "GET") return route.fulfill({ json: { notifications: state.notifications, total: state.notifications.length, unread: state.notifications.filter((item) => !item.is_read).length } });
    if (path === "/api/notifications/notice-1/read" && request.method() === "POST") {
      state.notifications[0].is_read = true; state.writes.push("read"); return route.fulfill({ json: { notification: state.notifications[0] } });
    }
    if (path === "/api/support" && request.method() === "GET") return route.fulfill({ json: { requests: state.requests } });
    if (path === "/api/support" && request.method() === "POST") {
      const payload = request.postDataJSON(); state.writes.push("support");
      state.requests.push({ id: "support-1", ...payload, status: "open", created_at: "2026-12-01T10:00:00Z", updated_at: "2026-12-01T10:00:00Z" });
      return route.fulfill({ status: 201, json: { request: state.requests[0], replayed: false } });
    }
    if (url.origin === "http://127.0.0.1:5173") return route.continue();
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) return route.fulfill({ status: 501, json: { detail: "Unexpected request" } });
    return route.abort();
  });
  await page.goto("/notifications");
  await expect(page.getByRole("heading", { name: "Order delivered" })).toBeVisible();
  await page.getByRole("button", { name: "Mark as read" }).click();
  await page.getByLabel("In-app notifications").uncheck();
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByRole("status")).toContainText("Notification preferences saved.");
  await page.goto("/support");
  await page.getByLabel("Subject").fill("Delivery follow-up");
  await page.getByLabel("Description").fill("Please help me confirm the completed delivery details.");
  await page.getByRole("button", { name: "Submit request" }).click();
  await expect(page.getByRole("heading", { name: "Delivery follow-up" })).toBeVisible();
  expect(state.writes).toEqual(["read", "preferences", "support"]);
});
