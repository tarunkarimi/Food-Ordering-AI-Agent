import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("restaurants listing customer guards", () => {
  it("forces business_type=restaurant on the Restaurants tab fetch", () => {
    const app = readFileSync(join(root, "src/App.jsx"), "utf8");
    assert.match(app, /route\.page === "restaurants"/);
    assert.match(
      app,
      /Customer Restaurants tab must never list grocery[\s\S]*params\.set\("business_type", "restaurant"\)/,
    );
    assert.match(
      app,
      /Defense in depth: customer restaurant discovery never renders grocery tenants/,
    );
  });

  it("labels residual demo empty menus honestly when metadata is present and offers clear filters", () => {
    const page = readFileSync(join(root, "src/pages/CustomerPages.jsx"), "utf8");
    assert.match(page, /Demo listing · menu not loaded for ordering/);
    assert.match(page, /Clear filters/);
    assert.match(page, /Grocery stores are listed under/);
    assert.match(page, /setLocality\(""\)/);
    assert.match(page, /inputId="restaurants-catalog-search"/);
  });
});
