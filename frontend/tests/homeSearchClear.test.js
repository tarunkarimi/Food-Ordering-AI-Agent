import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("home search clear control", () => {
  it("keeps a single React clear button and suppresses the native search cancel icon", () => {
    const catalog = readFileSync(join(root, "src/components/FoodCatalog.jsx"), "utf8");
    const css = readFileSync(join(root, "src/App.css"), "utf8");

    assert.match(catalog, /aria-label="Clear search"/);
    assert.match(catalog, /type="search"/);
    assert.equal((catalog.match(/className="search-clear"/g) || []).length, 1);
    assert.match(css, /::-webkit-search-cancel-button/);
    assert.match(css, /display:\s*none/);
  });

  it("labels grocery and restaurant category all-chips differently on Home", () => {
    const page = readFileSync(join(root, "src/pages/CustomerPages.jsx"), "utf8");
    assert.match(page, /SHOP BY AISLE/);
    assert.match(page, /All items/);
    assert.match(page, /All dishes/);
    assert.match(page, /Produce for fresh fruit/);
    assert.match(page, /THE AISLES, IN THEIR OWN RHYTHM/);
    assert.match(page, /FROM THIS STORE/);
  });

  it("keeps Home search suggestions open while typing and guards blur close", () => {
    const page = readFileSync(join(root, "src/pages/CustomerPages.jsx"), "utf8");
    assert.match(page, /if \(value\.trim\(\)\.length >= 2\) setSearchOpen\(true\)/);
    assert.match(page, /shell\?\.contains\(document\.activeElement\)/);
    assert.match(page, /role="listbox"/);
    assert.match(page, /Search suggestions/);
  });
});
