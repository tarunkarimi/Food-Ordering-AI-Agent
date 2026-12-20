import { useEffect, useMemo, useState } from "react";
import { apiRequest } from "../auth/auth";

async function requestJson(path, options) {
  const response = await apiRequest(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data?.detail?.message || data?.detail || "The request could not be completed.");
  return data;
}

function PartnerCard({ title, children }) {
  return <section className="content-card"><h2>{title}</h2>{children}</section>;
}

export function RestaurantManagementPage() {
  const [restaurants, setRestaurants] = useState([]);
  const [selected, setSelected] = useState("");
  const [data, setData] = useState({ categories: [], items: [], inventory: [], staff: [], promotions: [], brands: [], variants: {} });
  const [analytics, setAnalytics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [newCategory, setNewCategory] = useState("");
  const [newItem, setNewItem] = useState({ title: "", category_id: "", price: "", unit_label: "", substitution_policy: "ask_customer" });
  const [stock, setStock] = useState({});
  const [profileDraft, setProfileDraft] = useState({});
  const [availability, setAvailability] = useState({ accepting_orders: true, temporary_closure_reason: "", schedules: [] });
  const [staffForm, setStaffForm] = useState({ email: "", role: "restaurant_menu_editor" });
  const [promotionForm, setPromotionForm] = useState({ code: "", description: "", promotion_type: "percentage", amount: "" });
  const [onboarding, setOnboarding] = useState({ name: "", business_type: "restaurant", description: "" });
  const [brandForm, setBrandForm] = useState({ name: "", image_url: "" });
  const [editingBrandId, setEditingBrandId] = useState(null);
  const [variantForm, setVariantForm] = useState({ item_id: "", name: "", sku: "", price: "" });
  const [days, setDays] = useState(30);

  const base = useMemo(() => selected ? `/api/partner/restaurants/${encodeURIComponent(selected)}` : "", [selected]);
  async function load() {
    setLoading(true); setError("");
    try {
      const list = await requestJson("/api/partner/restaurants");
      setRestaurants(list.restaurants || []);
      const slug = selected || list.restaurants?.[0]?.subdomain || "";
      if (!slug) { setLoading(false); return; }
      setSelected(slug);
      const [restaurant, categories, items, inventory, staff, promotions, availabilityData, analyticsData, brands] = await Promise.all([
        requestJson(`/api/partner/restaurants/${encodeURIComponent(slug)}`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/categories`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/items`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/inventory`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/staff`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/promotions`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/availability`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/analytics?days=${days}`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/brands`).catch(() => ({ brands: [] })),
      ]);
      const itemRows = items.items || [];
      const variantResponses = await Promise.all(itemRows.map((item) => requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/items/${encodeURIComponent(item.id)}/variants`).catch(() => ({ variants: [] }))));
      setData({ restaurant, categories: categories.categories || [], items: itemRows, inventory: inventory.inventory || [], staff: staff.staff || [], promotions: promotions.promotions || [], brands: brands.brands || [], variants: Object.fromEntries(itemRows.map((item, index) => [item.id, variantResponses[index].variants || []])) });
      setProfileDraft({ name: restaurant.name || "", description: restaurant.description || "", phone: restaurant.phone || "", contact_email: restaurant.contact_email || "", address: restaurant.address || "", locality: restaurant.locality || "", postal_code: restaurant.postal_code || "" });
      setAvailability({ accepting_orders: availabilityData.accepting_orders, temporary_closure_reason: availabilityData.temporary_closure_reason || "", schedules: availabilityData.schedules || [] });
      setAnalytics(analyticsData);
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, [selected, days]); // eslint-disable-line react-hooks/exhaustive-deps

  async function addCategory(event) {
    event.preventDefault();
    await requestJson(`${base}/categories`, { method: "POST", body: JSON.stringify({ name: newCategory }) });
    setNewCategory(""); await load();
  }
  async function createStore(event) {
    event.preventDefault();
    await requestJson("/api/partner/restaurants", { method: "POST", body: JSON.stringify(onboarding) });
    setOnboarding({ name: "", business_type: "restaurant", description: "" });
    await load();
  }
  async function addItem(event) {
    event.preventDefault();
    await requestJson(`${base}/items`, { method: "POST", body: JSON.stringify({ ...newItem, category_id: Number(newItem.category_id), price: Number(newItem.price) }) });
    setNewItem({ title: "", category_id: "", price: "", unit_label: "", substitution_policy: "ask_customer" }); await load();
  }
  async function adjust(itemId) {
    const delta = Number(stock[itemId]);
    if (!Number.isInteger(delta) || delta === 0) return;
    await requestJson(`${base}/inventory/${encodeURIComponent(itemId)}/adjust`, { method: "POST", body: JSON.stringify({ delta, reason: "Restaurant dashboard adjustment" }) });
    setStock((value) => ({ ...value, [itemId]: "" })); await load();
  }

  async function saveProfile(event) { event.preventDefault(); await requestJson(base, { method: "PATCH", body: JSON.stringify(profileDraft) }); await load(); }
  async function saveAvailability(event) { event.preventDefault(); await requestJson(`${base}/availability`, { method: "PUT", body: JSON.stringify(availability) }); await load(); }
  async function addStaff(event) { event.preventDefault(); await requestJson(`${base}/staff`, { method: "POST", body: JSON.stringify(staffForm) }); setStaffForm({ email: "", role: "restaurant_menu_editor" }); await load(); }
  async function removeStaff(id) { await requestJson(`${base}/staff/${id}`, { method: "DELETE" }); await load(); }
  async function addPromotion(event) { event.preventDefault(); await requestJson(`${base}/promotions`, { method: "POST", body: JSON.stringify({ ...promotionForm, amount: Number(promotionForm.amount) }) }); setPromotionForm({ code: "", description: "", promotion_type: "percentage", amount: "" }); await load(); }
  async function togglePromotion(id, active) { await requestJson(`${base}/promotions/${id}/activation?is_active=${!active}`, { method: "PATCH" }); await load(); }
  async function toggleCategory(category) { await requestJson(`${base}/categories/${category.id}`, { method: "PATCH", body: JSON.stringify({ name: category.name, display_order: category.display_order || 0, is_active: !category.is_active }) }); await load(); }
  async function removeCategory(id) { await requestJson(`${base}/categories/${id}`, { method: "DELETE" }); await load(); }
  async function toggleItem(item) { await requestJson(`${base}/items/${encodeURIComponent(item.id)}`, { method: "PATCH", body: JSON.stringify({ id: item.id, title: item.title, description: item.description, category_id: item.category_id, price: Number(item.price), is_available: !item.is_available, is_vegetarian: item.is_vegetarian, dietary_tags: item.dietary_tags || [], image_url: item.image_url, attributes: item.attributes || {}, display_order: item.display_order || 0, is_featured: Boolean(item.is_featured), brand_id: item.brand_id || null, unit_label: item.unit_label || null, unit_quantity: item.unit_quantity || null, substitution_policy: item.substitution_policy || "ask_customer" }) }); await load(); }
  async function removeItem(id) { await requestJson(`${base}/items/${encodeURIComponent(id)}`, { method: "DELETE" }); await load(); }
  async function saveBrand(event) { event.preventDefault(); await requestJson(editingBrandId ? `${base}/brands/${editingBrandId}` : `${base}/brands`, { method: editingBrandId ? "PATCH" : "POST", body: JSON.stringify(brandForm) }); setBrandForm({ name: "", image_url: "" }); setEditingBrandId(null); await load(); }
  async function removeBrand(id) { await requestJson(`${base}/brands/${id}`, { method: "DELETE" }); await load(); }
  async function saveVariant(event) { event.preventDefault(); const path = `${base}/items/${encodeURIComponent(variantForm.item_id)}/variants`; await requestJson(path, { method: "POST", body: JSON.stringify({ ...variantForm, price: Number(variantForm.price), is_available: true, attributes: {} }) }); setVariantForm({ item_id: "", name: "", sku: "", price: "" }); await load(); }
  async function removeVariant(itemId, variantId) { await requestJson(`${base}/items/${encodeURIComponent(itemId)}/variants/${variantId}`, { method: "DELETE" }); await load(); }

  if (loading && !data.restaurant) return <div className="page-state">Loading restaurant management…</div>;
  if (error) return <div className="page-error" role="alert">{error} <button type="button" className="secondary-action" onClick={() => void load()}>Retry</button></div>;
  if (!restaurants.length) return <div className="partner-management"><PartnerCard title="Start a store"><p>No store is assigned to this account yet. Create a restaurant, grocery, supermarket or convenience store to begin onboarding.</p><form onSubmit={createStore} className="stack-form"><input aria-label="New store name" value={onboarding.name} onChange={(event) => setOnboarding({ ...onboarding, name: event.target.value })} placeholder="Store name" required /><select aria-label="Business type" value={onboarding.business_type} onChange={(event) => setOnboarding({ ...onboarding, business_type: event.target.value })}><option value="restaurant">Restaurant</option><option value="grocery">Grocery</option><option value="supermarket">Supermarket</option><option value="convenience">Convenience store</option></select><textarea aria-label="New store description" value={onboarding.description} onChange={(event) => setOnboarding({ ...onboarding, description: event.target.value })} placeholder="Description" /><button className="primary-action" type="submit">Create store</button></form></PartnerCard></div>;
  return <div className="partner-management">
    <div className="page-heading"><p className="eyebrow">Restaurant partner</p><h1>Manage your restaurant</h1><p>Catalog, inventory, staff and business performance in one place.</p><select value={selected} onChange={(event) => setSelected(event.target.value)} aria-label="Restaurant"><option value="">Choose a restaurant</option>{restaurants.map((restaurant) => <option key={restaurant.subdomain} value={restaurant.subdomain}>{restaurant.name}</option>)}</select></div>
    <div className="stats-grid"><PartnerCard title="Orders"><strong>{analytics?.summary?.total_orders ?? 0}</strong><small>last {analytics?.days ?? 30} days</small></PartnerCard><PartnerCard title="Gross sales"><strong>₹{Number(analytics?.summary?.gross_sales || 0).toFixed(2)}</strong><small>persisted orders</small></PartnerCard><PartnerCard title="Average order"><strong>₹{Number(analytics?.summary?.average_order_value || 0).toFixed(2)}</strong><small>completed and open orders</small></PartnerCard></div>
    <PartnerCard title="Restaurant profile"><form onSubmit={saveProfile} className="stack-form"><input aria-label="Restaurant name" value={profileDraft.name || ""} onChange={(event) => setProfileDraft({ ...profileDraft, name: event.target.value })} required /><textarea aria-label="Description" value={profileDraft.description || ""} onChange={(event) => setProfileDraft({ ...profileDraft, description: event.target.value })} /><input aria-label="Phone" value={profileDraft.phone || ""} onChange={(event) => setProfileDraft({ ...profileDraft, phone: event.target.value })} /><input aria-label="Address" value={profileDraft.address || ""} onChange={(event) => setProfileDraft({ ...profileDraft, address: event.target.value })} /><button className="primary-action" type="submit">Save profile</button></form></PartnerCard>
    <PartnerCard title="Store status"><p><strong>{data.restaurant?.name}</strong> · {data.restaurant?.business_type || "restaurant"} · {data.restaurant?.operational_status} · {data.restaurant?.accepting_orders ? "Accepting orders" : "Orders paused"}</p><p>{data.restaurant?.verification_status === "approved" ? "Verified store" : "Verification: " + data.restaurant?.verification_status}</p></PartnerCard>
    <PartnerCard title="Hours and order acceptance"><form onSubmit={saveAvailability} className="stack-form"><label><input type="checkbox" checked={availability.accepting_orders} onChange={(event) => setAvailability({ ...availability, accepting_orders: event.target.checked })} /> Accept new orders</label><input aria-label="Closure reason" value={availability.temporary_closure_reason || ""} onChange={(event) => setAvailability({ ...availability, temporary_closure_reason: event.target.value })} placeholder="Temporary closure reason" /><button className="primary-action" type="submit">Save availability</button></form></PartnerCard>
    <div className="partner-grid"><PartnerCard title="Menu categories"><form onSubmit={addCategory} className="inline-form"><input value={newCategory} onChange={(event) => setNewCategory(event.target.value)} placeholder="New category" required /><button className="primary-action" type="submit">Add</button></form><ul>{data.categories.map((category) => <li key={category.id}>{category.name} <button type="button" className="text-action" onClick={() => void toggleCategory(category)}>{category.is_active ? "Hide" : "Show"}</button><button type="button" className="text-action" onClick={() => void removeCategory(category.id)}>Delete</button></li>)}</ul></PartnerCard>
    <PartnerCard title="Add product or menu item"><form onSubmit={addItem} className="stack-form"><input value={newItem.title} onChange={(event) => setNewItem({ ...newItem, title: event.target.value })} placeholder="Product or item name" required /><select value={newItem.category_id} onChange={(event) => setNewItem({ ...newItem, category_id: event.target.value })} required><option value="">Category</option>{data.categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</select><input type="number" min="0" step="0.01" value={newItem.price} onChange={(event) => setNewItem({ ...newItem, price: event.target.value })} placeholder="Price" required /><input value={newItem.unit_label || ""} onChange={(event) => setNewItem({ ...newItem, unit_label: event.target.value })} placeholder="Unit (kg, pack, each)" /><select value={newItem.substitution_policy || "ask_customer"} onChange={(event) => setNewItem({ ...newItem, substitution_policy: event.target.value })}><option value="ask_customer">Ask customer about substitutions</option><option value="allow_any">Allow store alternatives</option><option value="reject">Never substitute</option></select><button className="primary-action" type="submit">Create item</button></form></PartnerCard></div>
    <div className="partner-grid"><PartnerCard title="Brands"><form onSubmit={saveBrand} className="stack-form"><input aria-label="Brand name" value={brandForm.name} onChange={(event) => setBrandForm({ ...brandForm, name: event.target.value })} placeholder="Brand name" required /><input aria-label="Brand image" value={brandForm.image_url} onChange={(event) => setBrandForm({ ...brandForm, image_url: event.target.value })} placeholder="Image URL (optional)" /><button className="primary-action" type="submit">{editingBrandId ? "Save brand" : "Add brand"}</button></form><ul>{data.brands.map((brand) => <li key={brand.id}>{brand.name} <button type="button" className="text-action" onClick={() => { setEditingBrandId(brand.id); setBrandForm({ name: brand.name, image_url: brand.image_url || "" }); }}>Edit</button><button type="button" className="text-action" onClick={() => void removeBrand(brand.id)}>Delete</button></li>)}</ul></PartnerCard>
    <PartnerCard title="Product variants"><form onSubmit={saveVariant} className="stack-form"><select aria-label="Variant product" value={variantForm.item_id} onChange={(event) => setVariantForm({ ...variantForm, item_id: event.target.value })} required><option value="">Product</option>{data.items.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</select><input aria-label="Variant name" value={variantForm.name} onChange={(event) => setVariantForm({ ...variantForm, name: event.target.value })} placeholder="Variant name" required /><input aria-label="Variant SKU" value={variantForm.sku} onChange={(event) => setVariantForm({ ...variantForm, sku: event.target.value })} placeholder="SKU" /><input aria-label="Variant price" type="number" min="0" step="0.01" value={variantForm.price} onChange={(event) => setVariantForm({ ...variantForm, price: event.target.value })} placeholder="Variant amount" required /><button className="primary-action" type="submit">Add variant</button></form><ul>{Object.entries(data.variants).flatMap(([itemId, variants]) => variants.map((variant) => <li key={variant.id}>{variant.name} · ₹{variant.price} <button type="button" className="text-action" onClick={() => void removeVariant(itemId, variant.id)}>Delete</button></li>))}</ul></PartnerCard></div>
    <PartnerCard title="Products and menu items"><ul>{data.items.map((item) => <li key={item.id}>{item.title} · ₹{item.price}{item.unit_label ? ` / ${item.unit_label}` : ""} <button type="button" className="text-action" onClick={() => void toggleItem(item)}>{item.is_available ? "Mark unavailable" : "Make available"}</button><button type="button" className="text-action" onClick={() => void removeItem(item.id)}>Delete</button></li>)}</ul></PartnerCard>
    <PartnerCard title="Inventory"><div className="table-wrap"><table><thead><tr><th>Item</th><th>Stock</th><th>Adjustment</th><th /></tr></thead><tbody>{data.inventory.map((item) => <tr key={item.item_id}><td>{item.title}</td><td>{item.stock_quantity}</td><td><input aria-label={`Adjustment for ${item.title}`} value={stock[item.item_id] || ""} onChange={(event) => setStock({ ...stock, [item.item_id]: event.target.value })} type="number" /></td><td><button className="secondary-action" type="button" onClick={() => void adjust(item.item_id)}>Apply</button></td></tr>)}</tbody></table></div><p className="muted">Inventory updates are server-validated and cannot reduce stock below zero.</p></PartnerCard>
    <div className="partner-grid"><PartnerCard title="Staff"><form onSubmit={addStaff} className="stack-form"><input aria-label="Staff email" type="email" value={staffForm.email} onChange={(event) => setStaffForm({ ...staffForm, email: event.target.value })} placeholder="Staff email" required /><select value={staffForm.role} onChange={(event) => setStaffForm({ ...staffForm, role: event.target.value })}><option value="restaurant_menu_editor">Menu editor</option><option value="restaurant_manager">Manager</option><option value="restaurant_analyst">Analyst</option></select><button className="primary-action" type="submit">Add staff</button></form><ul>{data.staff.map((member) => <li key={member.id}>{member.email} · {member.role} <button type="button" className="text-action" onClick={() => void removeStaff(member.id)}>Remove</button></li>)}</ul>{!data.staff.length && <p>No staff members yet.</p>}</PartnerCard><PartnerCard title="Promotions"><form onSubmit={addPromotion} className="stack-form"><input aria-label="Promotion code" value={promotionForm.code} onChange={(event) => setPromotionForm({ ...promotionForm, code: event.target.value })} placeholder="Code" required /><input aria-label="Promotion description" value={promotionForm.description} onChange={(event) => setPromotionForm({ ...promotionForm, description: event.target.value })} placeholder="Description" required /><input aria-label="Promotion amount" type="number" min="0" step="0.01" value={promotionForm.amount} onChange={(event) => setPromotionForm({ ...promotionForm, amount: event.target.value })} placeholder="Amount" required /><button className="primary-action" type="submit">Create promotion</button></form><ul>{data.promotions.map((promotion) => <li key={promotion.id}>{promotion.code} · {promotion.is_active ? "active" : "draft"} <button type="button" className="text-action" onClick={() => void togglePromotion(promotion.id, promotion.is_active)}>{promotion.is_active ? "Deactivate" : "Activate"}</button></li>)}</ul></PartnerCard></div>
    <PartnerCard title="Analytics"><label>Date range <select value={days} onChange={(event) => setDays(Number(event.target.value))}><option value="7">7 days</option><option value="30">30 days</option><option value="90">90 days</option></select></label><p>{analytics?.summary?.completed_orders ?? 0} completed · {analytics?.summary?.cancelled_orders ?? 0} cancelled · {analytics?.summary?.rejected_orders ?? 0} rejected</p></PartnerCard>
  </div>;
}
