import { expect, test } from "@playwright/test";

const USER = { id: 991122, email: "menu-catalog@example.test", phone: null };
const CATEGORIES = [
  "Soups", "Vegetarian Starters", "Non-Vegetarian Starters", "Tandoor and Grilled",
  "Indian Vegetarian Mains", "Indian Non-Vegetarian Mains", "Dal and Lentils", "Biryani",
  "Rice and Pulao", "Chinese and Indo-Chinese", "Breads and Rotis", "Salads and Accompaniments",
  "Burgers, Sandwiches and Wraps", "Pizza and Pasta", "Breakfast", "Kids Menu", "Desserts", "Beverages",
];
const MENU = CATEGORIES.map((category, index) => ({
  id: `catalog-${String(index + 1).padStart(3, "0")}`,
  title: ["Tomato Soup", "Paneer Tikka", "Chicken Tikka", "Mushroom Tikka", "Kadai Paneer", "Butter Chicken", "Dal Tadka", "Chicken Dum Biryani", "Jeera Rice", "Veg Manchurian", "Garlic Naan", "Garden Salad", "Crispy Chicken Burger", "Margherita Pizza", "Idli Sambar", "Mini Veg Burger", "Gulab Jamun", "Masala Chai"][index],
  category,
  description: `Restaurant-prepared ${category.toLowerCase()} selection.`,
  base_price: 110 + index * 11,
  variations: [],
  is_vegetarian: ![2, 5, 7, 12].includes(index),
  is_spicy: [1, 2, 3, 5, 6, 7, 9, 12].includes(index),
  tags: index === 0 || index === 7 ? ["POPULAR"] : [],
  image_url: index === 0 ? "/images/food/unavailable-catalog-fixture.jpg" : null,
  available: true,
}));

test("expanded menu is organized, searchable, filterable and keeps cross-category cart adds", async ({ page }) => {
  const unexpected = [];
  const cart = new Map();
  let sessionId = "";
  let menuRequests = 0;
  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "synthetic-menu-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, USER);

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/auth/me" && request.method() === "GET") {
      await route.fulfill({ json: USER });
      return;
    }
    if (request.method() === "GET" && url.searchParams.get("subdomain") === "test" && ["/menu-api/", "/"].includes(path)) {
      menuRequests += 1;
      expect(url.searchParams.get("subdomain")).toBe("test");
      await route.fulfill({ json: { restaurant_name: "Catalog Test Kitchen", subdomain: "test", items: MENU } });
      return;
    }
    if (path === "/api/chats/state" && request.method() === "GET") {
      sessionId = url.searchParams.get("session_id") || sessionId;
      const items = [...cart.values()].map((item) => ({
        item_id: item.item_id,
        title: item.title,
        units: [{ key: `${item.item_id}|no_variant`, quantity: item.quantity, base_price: item.base_price, variation: null }],
      }));
      await route.fulfill({ json: { cart: { items } } });
      return;
    }
    if (path === "/api/chats/cart/add" && request.method() === "POST") {
      const body = request.postDataJSON();
      expect(body.subdomain).toBe("test");
      expect(body.restaurant_name).toBe("Catalog Test Kitchen");
      expect(body.session_id).toBe(sessionId);
      const item = MENU.find((entry) => entry.id === body.item_id);
      expect(item).toBeTruthy();
      cart.set(item.id, { item_id: item.id, title: item.title, base_price: item.base_price, quantity: (cart.get(item.id)?.quantity || 0) + body.quantity });
      await route.fulfill({ json: { success: true } });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      unexpected.push(`${request.method()} ${path}`);
      await route.fulfill({ status: 501, json: { detail: "Unexpected isolated test request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    unexpected.push(`${request.method()} ${url.origin}${path}`);
    await route.abort();
  });

  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/menu");
  await expect(page.getByRole("heading", { name: "Explore the menu" })).toBeVisible();
  await expect(page.locator(".catalog-result-label")).toHaveText("18 dishes");
  for (const category of CATEGORIES) await expect(page.getByRole("heading", { name: category, exact: true })).toBeVisible();
  await expect(page.locator(".menu-category-section")).toHaveCount(18);
  await expect(page.locator(".catalog-grid .food-photo")).toHaveCount(MENU.length);
  await expect(page.locator(".food-photo-unavailable-label")).toHaveCount(MENU.length);
  await page.locator(".food-photo-unavailable-label").first().evaluate((element) => element.scrollIntoView({ block: "center" }));
  await expect(page.locator(".food-card").first()).toHaveClass(/is-revealed/);
  await expect(page.locator(".food-photo-unavailable-label").first()).toHaveAttribute("aria-label", "Tomato Soup photo unavailable");

  await page.getByRole("button", { name: "Vegetarian", exact: true }).click();
  await expect(page.locator(".catalog-result-label")).toHaveText("14 dishes");
  await expect(page.getByRole("heading", { name: "Chicken Tikka", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Non-vegetarian", exact: true }).click();
  await expect(page.locator(".catalog-result-label")).toHaveText("4 dishes");
  const chickenTikkaCard = page.locator(".food-card").filter({ hasText: "Chicken Tikka" });
  await chickenTikkaCard.evaluate((element) => element.scrollIntoView({ block: "center" }));
  await expect(chickenTikkaCard).toHaveClass(/is-revealed/);
  await expect(page.getByRole("heading", { name: "Chicken Tikka", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "All dishes", exact: true }).click();

  await page.getByLabel("Search menu").fill("Chicken Dum Biryani");
  await expect(page.locator(".catalog-result-label")).toHaveText("1 dish");
  await expect(page.locator(".menu-category-section")).toHaveCount(1);
  await expect(page.getByRole("heading", { name: "Biryani", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Clear search" }).click();
  await page.getByLabel("Search menu").fill("POPULAR");
  await expect(page.locator(".catalog-result-label")).toHaveText("2 dishes");
  await page.getByRole("button", { name: "Clear search" }).click();

  const sort = page.getByLabel("Sort by");
  await sort.selectOption("price-low");
  const firstPrice = await page.locator(".catalog-grid .food-price strong").first().innerText();
  expect(firstPrice).toContain("110");

  const soupCard = page.getByRole("article").filter({ hasText: "Tomato Soup" });
  await soupCard.getByRole("button", { name: "Add" }).click();
  const biryaniCard = page.getByRole("article").filter({ hasText: "Chicken Dum Biryani" });
  await biryaniCard.getByRole("button", { name: "Add" }).click();
  expect([...cart.values()].map((item) => item.item_id)).toEqual(["catalog-001", "catalog-008"]);
  expect(menuRequests).toBeGreaterThan(0);
  expect(unexpected).toEqual([]);
});
