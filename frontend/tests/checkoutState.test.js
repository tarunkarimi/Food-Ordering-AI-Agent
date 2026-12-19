import test from "node:test";
import assert from "node:assert/strict";
import {
  clearCheckoutState,
  reconcileCheckoutState,
} from "../src/utils/checkoutState.js";

test("address request remains visible when refresh omits optional address fields", () => {
  const previous = {
    draft: { recipient_name: "Test Customer" },
    request: { missing_fields: ["phone"] },
    review: null,
  };
  const result = reconcileCheckoutState(previous, {
    delivery_address_collection_pending: true,
  });
  assert.deepEqual(result.request, { missing_fields: ["phone"] });
  assert.deepEqual(result.draft, previous.draft);
});

test("explicit address request cancellation clears the form", () => {
  const result = reconcileCheckoutState(
    { draft: { recipient_name: "Test Customer" }, request: { missing_fields: [] }, review: null },
    {
      delivery_address_collection_pending: false,
      delivery_address_draft: {},
    }
  );
  assert.equal(result.request, null);
  assert.deepEqual(result.draft, {});
});

test("order review remains visible on refresh", () => {
  const review = { restaurant_name: "Test Restaurant", subtotal: 10 };
  const result = reconcileCheckoutState(
    { draft: {}, request: null, review },
    { delivery_address_review: review }
  );
  assert.deepEqual(result.review, review);
  assert.equal(result.request, null);
});

test("checkout success explicitly clears review, request and draft", () => {
  const previous = {
    draft: { recipient_name: "Test Customer" },
    request: { missing_fields: [] },
    review: { restaurant_name: "Test Restaurant" },
  };
  const result = reconcileCheckoutState(previous, {
    delivery_address_collection_pending: false,
    delivery_address_draft: {},
    delivery_address_review: null,
  });
  assert.deepEqual(result, clearCheckoutState());
});

test("explicit restaurant switch invalidates pending checkout state", () => {
  const result = clearCheckoutState();
  assert.deepEqual(result, { draft: {}, request: null, review: null });
});

test("omitted checkout keys preserve active frontend state", () => {
  const previous = {
    draft: { city: "Hyderabad" },
    request: { missing_fields: ["phone"] },
    review: null,
  };
  const result = reconcileCheckoutState(previous, { cart: [] });
  assert.deepEqual(result, previous);
});
