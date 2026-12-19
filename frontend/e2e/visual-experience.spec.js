import { expect, test } from "@playwright/test";

const TEST_USER = {
  id: 990071,
  email: "foodai-visual@example.test",
  phone: null,
};

const MENU = [
  {
    id: "item-001",
    title: "Chicken Biryani",
    description: "Aromatic basmati rice with spicy chicken.",
    base_price: 220,
    variations: [],
  },
  {
    id: "item-002",
    title: "Paneer Butter Masala",
    description: "Paneer cooked in a rich tomato and butter gravy.",
    base_price: 180,
    variations: [],
  },
  {
    id: "item-003",
    title: "Masala Dosa",
    description: "Crispy dosa served with potato masala.",
    base_price: 100,
    variations: [],
  },
  {
    id: "item-004",
    title: "Veg Fried Rice",
    description: "Indo-Chinese fried rice with fresh vegetables.",
    base_price: 140,
    variations: [],
  },
  {
    id: "item-005",
    title: "Chicken 65",
    description: "Crispy spicy fried chicken.",
    base_price: 200,
    variations: [],
  },
];

const FOOD_IMAGE_PATHS = [
  "/images/food/chicken-biryani.jpg",
  "/images/food/paneer-butter-masala.jpg",
  "/images/food/masala-dosa.jpg",
  "/images/food/veg-fried-rice.jpg",
  "/images/food/chicken-65.jpg",
];

async function expectLocalFoodPhotos(page, expectedPaths, selector = ".food-photo img") {
  const images = page.locator(selector);
  await expect(images).toHaveCount(expectedPaths.length);
  await images.evaluateAll((elements) => elements.forEach((image) => { image.loading = "eager"; }));
  await expect.poll(() => images.evaluateAll((elements) => elements.every((image) => image.complete && image.naturalWidth > 0))).toBe(true);

  const paths = await images.evaluateAll((elements) => elements.map((image) => new URL(image.src).pathname));
  expect(paths).toEqual(expectedPaths);
  await expect(page.locator(".food-illustration, .food-art-dish, .food-photo-fallback")).toHaveCount(0);

  for (const path of [...expectedPaths, "/images/food/indian-meal.jpg"]) {
    expect(path).toMatch(/^\/images\/food\/[a-z0-9-]+\.jpg$/);
    const response = await page.request.get(new URL(path, "http://127.0.0.1:5173").toString());
    expect(response.ok(), `${path} should be served by the local frontend`).toBe(true);
    expect(response.headers()["content-type"]).toContain("image/jpeg");
  }
}

async function installAuthenticatedMocks(page, { reducedMotion = false, menu = MENU } = {}) {
  if (reducedMotion) await page.emulateMedia({ reducedMotion: "reduce" });

  await page.addInitScript((user) => {
    localStorage.setItem("food_agent_access_token", "synthetic-visual-token");
    localStorage.setItem("food_agent_user", JSON.stringify(user));
  }, TEST_USER);

  const unexpected = [];
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;

    if (path === "/api/auth/me" && request.method() === "GET") {
      await route.fulfill({ json: TEST_USER });
      return;
    }
    if (path === "/menu-api/" && request.method() === "GET") {
      expect(url.searchParams.get("subdomain")).toBe("test");
      await route.fulfill({
        json: { restaurant_name: "Visual Test Kitchen", subdomain: "test", items: menu },
      });
      return;
    }
    if (path === "/menu-api/restaurants" && request.method() === "GET") {
      await route.fulfill({ json: { restaurants: [], total: 0, offset: 0, limit: 100, facets: { cities: [], cuisines: [], localities: [] } } });
      return;
    }
    if (path === "/api/chats/state" && request.method() === "GET") {
      await route.fulfill({ json: { cart: { items: [] } } });
      return;
    }
    if (path.startsWith("/api/") || path.startsWith("/menu-api/")) {
      unexpected.push(`${request.method()} ${path}`);
      await route.fulfill({ status: 501, json: { detail: "Unexpected visual-test request." } });
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    unexpected.push(`${request.method()} ${url.origin}${path}`);
    await route.abort();
  });

  return unexpected;
}

test("login and signup share the FoodAI visual identity", async ({ page }) => {
  const pageErrors = [];
  const consoleErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith("/api/")) {
      await route.abort();
      return;
    }
    if (url.origin === "http://127.0.0.1:5173") {
      await route.continue();
      return;
    }
    await route.abort();
  });

  await page.setViewportSize({ width: 1365, height: 900 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  await expect(page.getByRole("region", { name: "FoodAI introduction" })).toBeVisible();
  await expect(page.locator(".auth-card")).toHaveAttribute("data-mode", "login");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  await expect(page.locator(".auth-card")).toHaveAttribute("data-mode", "signup");
  expect(await page.locator(".auth-heading").evaluate((element) => getComputedStyle(element).animationName)).toBe("auth-mode-forward");
  await expect(page.getByLabel("Password", { exact: true })).toBeVisible();
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await page.locator(".auth-heading").evaluate((element) => getComputedStyle(element).animationName)).toBe("none");
  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test("home and menu motion respect reduced motion and mobile width", async ({ page }) => {
  const unexpected = await installAuthenticatedMocks(page, { reducedMotion: true });
  const pageErrors = [];
  const consoleErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /Good food/ })).toBeVisible();
  await expect(page.getByRole("img", { name: /locally photographed Indian food/i })).toBeVisible();
  await expect(page.getByRole("img", { name: "Chicken Biryani prepared dish" }).first()).toBeVisible();
  await expect(page.locator(".food-illustration, .food-art-dish, .food-photo-fallback")).toHaveCount(0);
  await expect(page.getByText("Photo coming soon")).toHaveCount(0);

  const motionStyle = await page.locator(".home-hero-copy h1").evaluate((element) => ({
    animation: getComputedStyle(element).animationName,
    scrollBehavior: getComputedStyle(document.documentElement).scrollBehavior,
  }));
  expect(motionStyle.animation).toBe("none");
  expect(motionStyle.scrollBehavior).toBe("auto");

  const width = await page.evaluate(() => ({
    document: document.documentElement.scrollWidth,
    viewport: window.innerWidth,
  }));
  expect(width.document).toBeLessThanOrEqual(width.viewport + 1);

  await page.getByRole("button", { name: "Explore menu" }).first().click();
  await expect(page).toHaveURL(/\/menu$/);
  await expect(page.getByRole("heading", { name: "Explore the menu" })).toBeVisible();
  await expectLocalFoodPhotos(page, FOOD_IMAGE_PATHS);
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
  await page.goForward();
  await expect(page).toHaveURL(/\/menu$/);

  expect(unexpected).toEqual([]);
  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test("menu photographs converge toward center without text cards, overflow, or reduced-motion movement", async ({ page }) => {
  const unexpected = await installAuthenticatedMocks(page);
  await page.setViewportSize({ width: 1365, height: 900 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Good food. Good mood." })).toBeVisible();
  await expect(page.locator(".hero-menu-stamp, .editorial-pick")).toHaveCount(0);
  await expect(page.locator(".food-motion-image")).toHaveCount(5);
  await expect(page.getByText(/ON THE MENU|ANOTHER MENU PICK|MENU PICK 0[1-5]/)).toHaveCount(0);
  await expectLocalFoodPhotos(page, FOOD_IMAGE_PATHS.slice(0, 4), ".home-featured-grid .food-photo img");
  await expectLocalFoodPhotos(page, FOOD_IMAGE_PATHS, ".food-motion-stage .food-photo img");
  await expect(page.locator(".food-motion-stage")).toHaveText("");
  await expect.poll(() => page.locator(".food-motion-image").evaluateAll((elements) => elements.every((element) => getComputedStyle(element).getPropertyValue("--motion-x").trim().endsWith("px")))).toBe(true);

  const section = page.locator('[data-testid="food-motion-section"]');
  await page.evaluate(() => {
    const target = document.querySelector('[data-testid="food-motion-section"]');
    window.scrollTo({ top: window.scrollY + target.getBoundingClientRect().top - window.innerHeight + 8, behavior: "instant" });
  });
  await expect.poll(() => section.evaluate((element) => Number(getComputedStyle(element).getPropertyValue("--editorial-progress")))).toBeLessThan(0.12);
  const initialX = await page.locator(".food-motion-image").evaluateAll((elements) => elements.map((element) => Math.abs(Number.parseFloat(getComputedStyle(element).getPropertyValue("--motion-x")))));
  const initialOuterOffset = Math.max(...initialX);
  expect(initialOuterOffset).toBeGreaterThan(200);

  await page.evaluate(() => window.scrollBy({ top: Math.round(window.innerHeight * 0.55), behavior: "instant" }));
  await expect.poll(() => section.evaluate((element) => Number(getComputedStyle(element).getPropertyValue("--editorial-progress")))).toBeGreaterThan(0.2);
  const convergedX = await page.locator(".food-motion-image").evaluateAll((elements) => elements.map((element) => Math.abs(Number.parseFloat(getComputedStyle(element).getPropertyValue("--motion-x")))));
  expect(Math.max(...convergedX)).toBeLessThan(initialOuterOffset);

  await page.evaluate(() => {
    const section = document.querySelector('[data-testid="food-motion-section"]');
    const documentTop = window.scrollY + section.getBoundingClientRect().top;
    window.scrollTo({ top: documentTop + section.offsetHeight, behavior: "instant" });
  });
  await expect.poll(() => section.evaluate((element) => Number(getComputedStyle(element).getPropertyValue("--editorial-progress")))).toBe(1);
  const finalX = await page.locator(".food-motion-image").evaluateAll((elements) => elements.map((element) => Number.parseFloat(getComputedStyle(element).getPropertyValue("--motion-x"))));
  expect(finalX.slice(1).map((x, index) => Math.abs(x - finalX[index])).every((gap) => gap > 170)).toBe(true);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect.poll(() => section.evaluate((element) => Number(getComputedStyle(element).getPropertyValue("--editorial-progress")))).toBe(0);
  const reducedMotionX = await page.locator(".food-motion-image").evaluateAll((elements) => elements.map((element) => getComputedStyle(element).getPropertyValue("--motion-x")));
  await page.evaluate(() => window.scrollBy({ top: 300, behavior: "instant" }));
  await expect.poll(() => section.evaluate((element) => Number(getComputedStyle(element).getPropertyValue("--editorial-progress")))).toBe(0);
  expect(await page.locator(".food-motion-image").evaluateAll((elements) => elements.map((element) => getComputedStyle(element).getPropertyValue("--motion-x")))).toEqual(reducedMotionX);
  const dimensions = await page.evaluate(() => ({ document: document.documentElement.scrollWidth, viewport: window.innerWidth }));
  expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport + 1);
  await page.setViewportSize({ width: 320, height: 720 });
  const narrowDimensions = await page.evaluate(() => ({
    document: document.documentElement.scrollWidth,
    viewport: window.innerWidth,
    offenders: [...document.querySelectorAll("body *")].map((element) => ({ element: element.tagName, className: String(element.className || ""), left: element.getBoundingClientRect().left, right: element.getBoundingClientRect().right, margin: getComputedStyle(element).marginLeft, width: getComputedStyle(element).width })).filter((entry) => entry.right > window.innerWidth + 1).slice(0, 8),
  }));
  expect(narrowDimensions.document, JSON.stringify(narrowDimensions.offenders)).toBeLessThanOrEqual(narrowDimensions.viewport + 1);
  expect(unexpected).toEqual([]);
});

test("opening hero fits desktop, tablet and mobile viewports and keeps independent local photo motion", async ({ page }, testInfo) => {
  const unexpected = await installAuthenticatedMocks(page);
  const viewports = [
    { width: 1366, height: 768 },
    { width: 1920, height: 1080 },
    { width: 768, height: 1024 },
    { width: 390, height: 844 },
    { width: 320, height: 720 },
  ];
  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    if (viewport === viewports[0]) await page.goto("/");
    await expect(page.getByRole("heading", { name: "Good food. Good mood." })).toBeVisible();
    const hero = page.locator(".home-hero");
    for (const selector of [".catalog-search", ".home-hero-actions .primary-action", ".home-hero-actions .secondary-action", ".hero-scroll-cue"]) {
      const bounds = await hero.locator(selector).boundingBox();
      const heroBounds = await hero.boundingBox();
      expect(bounds, `${selector} must be laid out at ${viewport.width}x${viewport.height}`).not.toBeNull();
      expect(bounds.y).toBeGreaterThanOrEqual(heroBounds.y - 1);
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(heroBounds.y + heroBounds.height + 1);
    }
    const dimensions = await page.evaluate(() => ({ document: document.documentElement.scrollWidth, viewport: window.innerWidth }));
    expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport + 1);
    if (process.env.FOODAI_CAPTURE_VISUALS === "1") {
      await page.screenshot({ path: testInfo.outputPath(`hero-${viewport.width}x${viewport.height}.png`) });
    }
  }
  const images = page.locator(".hero-photo-tile img");
  await expect(images).toHaveCount(5);
  await expect.poll(() => images.evaluateAll((elements) => elements.every((image) => image.complete && image.naturalWidth > 0))).toBe(true);
  const photoCollisions = await page.evaluate(() => {
    const rect = (element) => element.getBoundingClientRect();
    const intersects = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    const tiles = [...document.querySelectorAll(".hero-photo-tile")].filter((tile) => getComputedStyle(tile).display !== "none");
    const copy = [...document.querySelectorAll(".home-hero-copy h1, .home-hero-copy .catalog-search, .home-hero-copy .home-hero-actions")];
    return tiles.flatMap((tile) => copy.filter((element) => intersects(rect(tile), rect(element))).map((element) => element.className || element.tagName));
  });
  expect(photoCollisions).toEqual([]);
  const motionBefore = await page.locator(".hero-photo-tile").first().evaluate((element) => element.getAnimations()[0]?.currentTime || 0);
  await expect.poll(() => page.locator(".hero-photo-tile").first().evaluate((element, before) => (element.getAnimations()[0]?.currentTime || 0) > before, motionBefore)).toBe(true);
  const durations = await page.locator(".hero-photo-tile").evaluateAll((elements) => elements.map((element) => getComputedStyle(element).animationDuration));
  expect(new Set(durations).size).toBeGreaterThan(1);

  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await page.locator(".hero-photo-tile").first().evaluate((element) => getComputedStyle(element).animationName)).toBe("none");
  expect(unexpected).toEqual([]);
});

test("every current dish uses its own local food photograph on home and Explore", async ({ page }) => {
  const unexpected = await installAuthenticatedMocks(page);
  await page.setViewportSize({ width: 1365, height: 900 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Good food. Good mood." })).toBeVisible();
  await expectLocalFoodPhotos(page, FOOD_IMAGE_PATHS.slice(0, 4), ".home-featured-grid .food-photo img");

  await page.goto("/menu");
  await expect(page.getByRole("heading", { name: "Explore the menu" })).toBeVisible();
  await expectLocalFoodPhotos(page, FOOD_IMAGE_PATHS, ".catalog-grid .food-photo img");
  for (const title of MENU.slice(1).map((item) => item.title)) {
    await expect(page.locator(`img[alt="${title} prepared dish"]`)).toHaveCount(1);
  }
  expect(unexpected).toEqual([]);
});

test("menu cards reveal as they enter the viewport and remain visible with reduced motion", async ({ page }) => {
  const menu = [
    ...MENU,
    ...Array.from({ length: 6 }, (_, index) => ({
      id: `visual-item-${index + 2}`,
      title: MENU[index % MENU.length].title,
      description: "Synthetic menu data used only by this visual test.",
      category: "Comfort food",
      base_price: 190 + index,
      is_vegetarian: true,
    })),
  ];
  const unexpected = await installAuthenticatedMocks(page, { menu });
  await page.setViewportSize({ width: 1365, height: 700 });
  await page.goto("/menu");
  await expect(page.getByRole("heading", { name: "Explore the menu" })).toBeVisible();
  const cards = page.locator(".catalog-grid .food-card");
  await expect(cards).toHaveCount(11);
  const lastCard = cards.nth(10);
  expect(await lastCard.evaluate((element) => element.classList.contains("is-revealed"))).toBe(false);
  await page.evaluate(() => document.querySelectorAll(".catalog-grid .food-card")[10].scrollIntoView({ block: "center" }));
  await expect(lastCard).toHaveClass(/is-revealed/);

  await page.emulateMedia({ reducedMotion: "reduce" });
  const cardStyle = await lastCard.evaluate((element) => ({
    visibility: getComputedStyle(element).visibility,
    opacity: getComputedStyle(element).opacity,
    transitionDuration: getComputedStyle(element).transitionDuration,
  }));
  expect(cardStyle).toEqual({ visibility: "visible", opacity: "1", transitionDuration: "0s" });
  expect(unexpected).toEqual([]);
});
