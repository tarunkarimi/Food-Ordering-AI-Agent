import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("favorites page customer guards", () => {
  it("scopes Favorites to restaurants and offers discovery from empty state", () => {
    const page = readFileSync(join(root, "src/pages/CustomerPages.jsx"), "utf8");
    assert.match(page, /favorites-page/);
    assert.match(
      page,
      /Grocery stores and individual[\s\S]*dishes are not part of Favorites/,
    );
    assert.match(page, /Explore restaurants/);
    assert.match(page, /Remove \$\{favorite\.name\} from favorites/);
    assert.match(page, /Restaurant unavailable in the live catalog/);
  });

  it("clears favorites state when the authenticated load fails", () => {
    const app = readFileSync(join(root, "src/App.jsx"), "utf8");
    assert.match(app, /setFavorites\(\[\]\);/);
    assert.match(app, /Saved restaurants could not be loaded/);
  });
});
