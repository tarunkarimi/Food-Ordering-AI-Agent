import { expect, test } from "@playwright/test";

const USER = { id: 991241, email: "customer-engagement@example.test", phone: null };
const RESTAURANT = {
  subdomain: "alpha",
  name: "Alpha Kitchen",
  city: "Hyderabad",
  locality: "Banjara Hills",
  cuisine_types: ["South Indian"],
  item_count: 1,
  available_item_count: 1,
  searchable_dishes: ["Alpha Dosa"],
  searchable_menu_terms: ["Breakfast"],
  average_rating: 4.7,
  delivery_estimate_minutes: 25,
  minimum_order_value: 100,
  delivery_available: true,
};

test("customer can save a restaurant and submit a verified completed-order review", async ({ page }) => {
  const favorites = new Map();
  const reviews = [];
  const unexpected = [];

  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "customer-engagement-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, USER);

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    if (path === "/api/auth/me" && method === "GET") {
      await route.fulfill({ json: USER });
      return;
    }
    if (path === "/api/restaurants/favorites" && method === "GET") {
      await route.fulfill({ json: { favorites: [...favorites.values()] } });
      return;
    }
    if (path === "/api/restaurants/favorites/alpha" && method === "PUT") {
      const favorite = { subdomain: "alpha", name: RESTAURANT.name };
      favorites.set("alpha", favorite);
      await route.fulfill({ json: { favorite } });
      return;
    }
    if (path === "/api/restaurants/favorites/alpha" && method === "DELETE") {
      favorites.delete("alpha");
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    if (path === "/api/restaurants/alpha/reviews" && method === "GET") {
      await route.fulfill({
        json: {
          subdomain: "alpha",
          reviews: [...reviews],
          total: reviews.length,
          average_rating: reviews.length ? 4 : null,
          eligible_orders: reviews.length ? [] : [{ order_id: "COMPLETED-ORDER-001", created_at: "2026-01-01T00:00:00Z" }],
        },
      });
      return;
    }
    if (path === "/api/restaurants/alpha/reviews" && method === "POST") {
      const payload = request.postDataJSON();
      expect(payload.order_id).toBe("COMPLETED-ORDER-001");
      expect(payload.rating).toBe(4);
      reviews.push({
        id: 1,
        order_id: payload.order_id,
        rating: payload.rating,
        review_text: payload.review_text,
        created_at: "2026-01-02T00:00:00Z",
        verified_purchase: true,
      });
      await route.fulfill({ status: 201, json: { review: reviews[0] } });
      return;
    }
    if (path === "/menu-api/restaurants" && method === "GET") {
      await route.fulfill({ json: { restaurants: [RESTAURANT], total: 1, offset: 0, limit: 50 } });
      return;
    }
    if (path === "/menu-api/restaurants/alpha" && method === "GET") {
      await route.fulfill({ json: { ...RESTAURANT, restaurant_name: RESTAURANT.name, items: [] } });
      return;
    }
    if (path === "/menu-api/" && method === "GET") {
      await route.fulfill({ json: { restaurant_name: "Test Restaurant", subdomain: "test", items: [] } });
      return;
    }
    if (path === "/api/chats/state" && method === "GET") {
      await route.fulfill({ json: { cart: { items: [] } } });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      unexpected.push(`${method} ${path}`);
      await route.fulfill({ status: 501, json: { detail: "Unexpected test request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    unexpected.push(`${method} ${url.origin}${path}`);
    await route.abort();
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/restaurants");
  await expect(page.getByText("Rating 4.7 / 5")).toBeVisible();
  await expect(page.getByText("25 min estimated delivery")).toBeVisible();
  await page.getByRole("button", { name: "Save Alpha Kitchen to favorites" }).click();
  await expect(page.getByRole("button", { name: "Remove Alpha Kitchen from favorites" })).toBeVisible();
  await page.getByRole("link", { name: "Favorites" }).click();
  await expect(page.getByRole("heading", { name: "Alpha Kitchen" })).toBeVisible();
  await page.getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("No saved restaurants yet")).toBeVisible();

  await page.getByRole("link", { name: "Restaurants" }).click();
  await page.getByRole("button", { name: "View restaurant" }).click();
  await expect(page.getByRole("heading", { name: "Customer reviews" })).toBeVisible();
  await page.getByLabel("Completed order").selectOption("COMPLETED-ORDER-001");
  await page.getByLabel("Rating").selectOption("4");
  await page.getByLabel("Your review").fill("Fresh food and kind service.");
  await page.getByRole("button", { name: "Submit verified review" }).click();
  await expect(page.getByText("Your verified review was submitted.")).toBeVisible();
  await expect(page.getByText("Fresh food and kind service.")).toBeVisible();
  await expect(page.getByText("Verified purchase")).toBeVisible();
  expect(unexpected).toEqual([]);
});

test("homepage discovery, combined catalog filters, sorting, and server pagination", async ({ page }) => {
  const restaurants = Array.from({ length: 13 }, (_, index) => {
    const number = index + 1;
    return {
      subdomain: `restaurant-${String(number).padStart(2, "0")}`,
      name: `Restaurant ${String(number).padStart(2, "0")}`,
      city: number % 2 ? "Hyderabad" : "Secunderabad",
      locality: `Locality ${number}`,
      cuisine_types: [number <= 7 || number === 13 ? "South Indian" : "North Indian"],
      item_count: 2,
      available_item_count: 2,
      searchable_dishes: [number === 13 ? "Cardamom Tea" : `Dish ${number}`],
      searchable_menu_terms: ["Breakfast"],
      average_rating: number / 3,
      delivery_estimate_minutes: 20 + number,
      minimum_order_value: number * 10,
      delivery_available: number % 2 === 1,
      menu_price_min: 80 + number,
      menu_price_max: 500 + number,
      vegetarian_available: true,
      non_vegetarian_available: true,
    };
  });
  const facets = {
    cities: [{ name: "Hyderabad", count: 7 }, { name: "Secunderabad", count: 6 }],
    cuisines: [{ name: "North Indian", count: 5 }, { name: "South Indian", count: 8 }],
    localities: restaurants.map((restaurant) => ({ name: restaurant.locality, count: 1 })),
  };
  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "customer-engagement-token");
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
    if (path === "/api/restaurants/favorites" && request.method() === "GET") {
      await route.fulfill({ json: { favorites: [] } });
      return;
    }
    if (path === "/menu-api/restaurants" && request.method() === "GET") {
      const params = url.searchParams;
      let matches = [...restaurants];
      const query = (params.get("q") || "").toLowerCase();
      if (query) matches = matches.filter((entry) => [entry.name, ...entry.cuisine_types, ...entry.searchable_dishes, ...entry.searchable_menu_terms].join(" ").toLowerCase().includes(query));
      if (params.get("city")) matches = matches.filter((entry) => entry.city === params.get("city"));
      if (params.get("cuisine")) matches = matches.filter((entry) => entry.cuisine_types.includes(params.get("cuisine")));
      if (params.get("locality")) matches = matches.filter((entry) => entry.locality === params.get("locality"));
      if (params.get("delivery") === "available") matches = matches.filter((entry) => entry.delivery_available);
      if (params.get("delivery") === "unavailable") matches = matches.filter((entry) => !entry.delivery_available);
      if (params.get("diet") === "vegetarian") matches = matches.filter((entry) => entry.vegetarian_available);
      if (params.get("diet") === "non-vegetarian") matches = matches.filter((entry) => entry.non_vegetarian_available);
      if (params.get("menu_price") === "under-200") matches = matches.filter((entry) => entry.menu_price_min < 200);
      if (params.get("menu_price") === "200-400") matches = matches.filter((entry) => entry.menu_price_min <= 400 && entry.menu_price_max >= 200);
      if (params.get("menu_price") === "over-400") matches = matches.filter((entry) => entry.menu_price_max > 400);
      if (params.get("min_rating")) matches = matches.filter((entry) => entry.average_rating >= Number(params.get("min_rating")));
      if (params.get("sort") === "rating") matches.sort((left, right) => right.average_rating - left.average_rating);
      else if (params.get("sort") === "delivery-time") matches.sort((left, right) => left.delivery_estimate_minutes - right.delivery_estimate_minutes);
      else if (params.get("sort") === "minimum-order") matches.sort((left, right) => left.minimum_order_value - right.minimum_order_value);
      else matches.sort((left, right) => left.name.localeCompare(right.name));
      const total = matches.length;
      const offset = Number(params.get("offset") || 0);
      const limit = Number(params.get("limit") || 12);
      await route.fulfill({ json: { restaurants: matches.slice(offset, offset + limit), total, offset, limit, facets } });
      return;
    }
    if (path === "/menu-api/" && request.method() === "GET") {
      await route.fulfill({ json: { restaurant_name: "Test Restaurant", subdomain: "test", items: [] } });
      return;
    }
    if (path === "/api/chats/state" && request.method() === "GET") {
      await route.fulfill({ json: { cart: { items: [] } } });
      return;
    }
    if (path.startsWith("/api/ordering-intelligence")) {
      await route.fulfill({ json: { suggestions: [] } });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      await route.fulfill({ status: 501, json: { detail: "Unexpected test request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    await route.abort();
  });

  await page.setViewportSize({ width: 1366, height: 900 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Find your next table." })).toBeVisible();
  await expect(page.getByRole("button", { name: /South Indian 8/ })).toBeVisible();
  await page.getByRole("button", { name: "View all restaurants" }).click();
  await expect(page.getByText("Showing 1–12 of 13")).toBeVisible();
  expect(await page.locator(".restaurants-page > .catalog-toolbar").evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  await page.getByRole("button", { name: "Next restaurant page" }).click();
  await expect(page.getByText("Showing 13–13 of 13")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Restaurant 13" })).toBeVisible();
  await page.getByRole("button", { name: "Previous restaurant page" }).click();
  await page.getByLabel("Search restaurants").fill("Cardamom Tea");
  await expect(page.getByRole("heading", { name: "Restaurant 13" })).toBeVisible();
  const combinedFilterRequest = page.waitForRequest((request) => {
    const requestUrl = new URL(request.url());
    return requestUrl.pathname === "/menu-api/restaurants" &&
      requestUrl.searchParams.get("q") === "Cardamom Tea" &&
      requestUrl.searchParams.get("cuisine") === "South Indian";
  });
  await page.getByLabel("Filter by cuisine").selectOption("South Indian");
  await combinedFilterRequest;
  await expect(page.getByText("Showing 1–1 of 1")).toBeVisible();
  await page.getByRole("button", { name: "Clear search" }).click();
  await page.getByLabel("Filter by cuisine").selectOption("");
  await page.getByLabel("Sort restaurants").selectOption("rating");
  await expect(page.locator(".restaurant-card h2").first()).toHaveText("Restaurant 13");
  await page.setViewportSize({ width: 768, height: 1024 });
  await expect(page.getByRole("heading", { name: "Restaurants" })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("heading", { name: "Restaurants" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});

test("restaurant discovery shows an API error and retries to an empty state", async ({ page }) => {
  let probeRequests = 0;
  let probeFailed = false;
  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "customer-engagement-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, USER);
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/auth/me" && request.method() === "GET") {
      await route.fulfill({ json: USER });
    } else if (path === "/api/restaurants/favorites" && request.method() === "GET") {
      await route.fulfill({ json: { favorites: [] } });
    } else if (path === "/menu-api/restaurants" && request.method() === "GET") {
      if (url.searchParams.get("q") === "retry-check") {
        probeRequests += 1;
      }
      if (url.searchParams.get("q") === "retry-check" && !probeFailed) {
        probeFailed = true;
        await route.fulfill({ status: 503, json: { detail: "Catalog unavailable" } });
      } else {
        await route.fulfill({ json: { restaurants: [], total: 0, offset: Number(url.searchParams.get("offset") || 0), limit: Number(url.searchParams.get("limit") || 100), facets: { cities: [], cuisines: [], localities: [] } } });
      }
    } else if (path === "/menu-api/" && request.method() === "GET") {
      await route.fulfill({ json: { restaurant_name: "Test Restaurant", subdomain: "test", items: [] } });
    } else if (path === "/api/chats/state" && request.method() === "GET") {
      await route.fulfill({ json: { cart: { items: [] } } });
    } else if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      await route.fulfill({ status: 501, json: { detail: "Unexpected test request." } });
    } else if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
    } else {
      await route.abort();
    }
  });

  await page.goto("/restaurants");
  await page.getByLabel("Search restaurants").fill("retry-check");
  await expect(page.getByRole("alert")).toContainText("Could not load restaurants. Please try again.");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("No restaurants match those filters")).toBeVisible();
  expect(probeRequests).toBe(2);
});
