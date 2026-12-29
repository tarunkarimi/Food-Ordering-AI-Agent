import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("assistant empty-menu and restaurant context", () => {
  it("builds restaurant-aware greetings and resets on restaurant switch", () => {
    const app = readFileSync(join(root, "src/App.jsx"), "utf8");
    assert.match(app, /function buildAssistantGreeting/);
    assert.match(app, /does not yet have a verified orderable menu/);
    assert.match(app, /assistantRestaurantRef/);
    assert.match(app, /Previous restaurant chat turns were cleared/);
    assert.match(app, /restaurantMetadata=\{restaurantMetadata\}/);
  });

  it("surfaces honest empty/demo copy on the assistant page", () => {
    const page = readFileSync(join(root, "src/pages/CustomerPages.jsx"), "utf8");
    assert.match(page, /assistant-page/);
    assert.match(page, /discovery listing without a verified menu/);
    assert.match(page, /will not invent dishes/);
    assert.match(page, /maxLength=\{2000\}/);
    assert.match(page, /What do you recommend\?/);
  });
});
