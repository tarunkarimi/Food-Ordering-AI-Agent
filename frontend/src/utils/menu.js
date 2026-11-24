export function formatCurrency(value) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(Number(value) || 0);
}

export function getMenuItemCategory(item) {
  const category = [item?.category, item?.category_name, item?.menu_category]
    .find((value) => typeof value === "string");
  return category?.trim() || "";
}

export function isMenuItemAvailable(item) {
  for (const field of ["available", "is_available", "is_active"]) {
    if (field in (item || {}) && typeof item[field] !== "boolean") return false;
    if (item?.[field] === false) return false;
  }
  if ("status" in (item || {})) {
    if (typeof item.status !== "string") return false;
    if (!["available", "active", "in stock", "in_stock"].includes(item.status.trim().toLowerCase())) return false;
  }
  return true;
}
