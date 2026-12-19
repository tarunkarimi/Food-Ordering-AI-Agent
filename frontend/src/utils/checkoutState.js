export function reconcileCheckoutState(previous, state) {
  const next = {
    draft: previous?.draft ?? {},
    request: previous?.request ?? null,
    review: previous?.review ?? null,
  };

  if (Object.prototype.hasOwnProperty.call(state || {}, "delivery_address_draft")) {
    const draft = state.delivery_address_draft;
    next.draft =
      draft && typeof draft === "object" && !Array.isArray(draft)
        ? draft
        : {};
  }

  if (Object.prototype.hasOwnProperty.call(state || {}, "delivery_address_collection_pending")) {
    if (state.delivery_address_collection_pending === false) {
      next.request = null;
    } else if (state.delivery_address_collection_pending === true) {
      const missingFields = Array.isArray(state.delivery_address_missing_fields)
        ? state.delivery_address_missing_fields
        : previous?.request?.missing_fields || [];
      next.request = { missing_fields: missingFields };
    }
  }

  if (Object.prototype.hasOwnProperty.call(state || {}, "delivery_address_review")) {
    const review = state.delivery_address_review;
    next.review =
      review && typeof review === "object" && !Array.isArray(review)
        ? review
        : null;
  }

  if (next.review) {
    next.request = null;
  }

  return next;
}

export function clearCheckoutState() {
  return {
    draft: {},
    request: null,
    review: null,
  };
}
