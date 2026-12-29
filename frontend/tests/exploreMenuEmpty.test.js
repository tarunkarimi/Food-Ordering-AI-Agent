import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("explore menu empty and demo states", () => {
  it("distinguishes demo discovery empty menus from filter misses and API errors", () => {
    const page = readFileSync(join(root, "src/pages/CustomerPages.jsx"), "utf8");
    assert.match(page, /explore-menu-page/);
    assert.match(page, /Menu not yet verified/);
    assert.match(page, /discovery listing/);
    assert.match(page, /This menu is empty/);
    assert.match(page, /Recommended \(menu order\)/);
    assert.match(page, /inputId="explore-menu-search"/);
    assert.match(page, /restaurantMetadata\?\.item_count/);
    assert.match(page, /catalogItemCount/);
    assert.match(page, /sortOrder === "recommended" \? groupedItems/);
    assert.match(page, /Price: low to high/);
  });

  it("does not treat a successful empty catalog as a menu verification failure", () => {
    const app = readFileSync(join(root, "src/App.jsx"), "utf8");
    assert.match(
      app,
      /Successful empty catalogs \(including demo discovery listings\) are not API failures/,
    );
    assert.doesNotMatch(
      app,
      /The restaurant returned an empty menu/,
    );
  });

  it("keeps menu timeout messaging distinct from empty catalogs", () => {
    const app = readFileSync(join(root, "src/App.jsx"), "utf8");
    assert.match(app, /The menu request timed out\. Please try again\./);
    assert.match(app, /timed out/i);
    assert.match(app, /catch \(error\)/);
  });
});
