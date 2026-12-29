import assert from "node:assert/strict";
import test from "node:test";
import {
  canCustomerCancelOrder,
  formatOrderStatusLabel,
} from "../src/orders/orderStatus.js";

test("formatOrderStatusLabel humanizes underscores without Capital_pending artifacts", () => {
  assert.equal(formatOrderStatusLabel("payment_pending"), "Payment Pending");
  assert.equal(formatOrderStatusLabel("out_for_delivery"), "Out For Delivery");
  assert.equal(formatOrderStatusLabel("confirmed"), "Confirmed");
  assert.equal(formatOrderStatusLabel(""), "Status unavailable");
});

test("canCustomerCancelOrder matches menu-backend cancellable states", () => {
  assert.equal(canCustomerCancelOrder({ status: "confirmed" }), true);
  assert.equal(canCustomerCancelOrder({ status: "payment_pending" }), true);
  assert.equal(canCustomerCancelOrder({ status: "preparing" }), false);
  assert.equal(canCustomerCancelOrder({ status: "cancelled" }), false);
  assert.equal(canCustomerCancelOrder({ status: "delivered" }), false);
});
