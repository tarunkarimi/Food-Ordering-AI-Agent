export function formatOrderStatusLabel(status) {
  const raw = String(status || "").trim();
  if (!raw) return "Status unavailable";
  return raw
    .replaceAll("_", " ")
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(" ");
}

export function canCustomerCancelOrder(order) {
  const normalized = String(order?.status || "").toLowerCase();
  return normalized === "confirmed" || normalized === "payment_pending";
}
