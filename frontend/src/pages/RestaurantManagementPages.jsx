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
  const [data, setData] = useState({ categories: [], items: [], inventory: [], staff: [], promotions: [] });
  const [analytics, setAnalytics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [newCategory, setNewCategory] = useState("");
  const [newItem, setNewItem] = useState({ title: "", category_id: "", price: "" });
  const [stock, setStock] = useState({});

  const base = useMemo(() => selected ? `/api/partner/restaurants/${encodeURIComponent(selected)}` : "", [selected]);
  async function load() {
    setLoading(true); setError("");
    try {
      const list = await requestJson("/api/partner/restaurants");
      setRestaurants(list.restaurants || []);
      const slug = selected || list.restaurants?.[0]?.subdomain || "";
      if (!slug) { setLoading(false); return; }
      setSelected(slug);
      const [restaurant, categories, items, inventory, staff, promotions, analyticsData] = await Promise.all([
        requestJson(`/api/partner/restaurants/${encodeURIComponent(slug)}`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/categories`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/items`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/inventory`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/staff`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/promotions`),
        requestJson(`${base || `/api/partner/restaurants/${encodeURIComponent(slug)}`}/analytics`),
      ]);
      setData({ restaurant, categories: categories.categories || [], items: items.items || [], inventory: inventory.inventory || [], staff: staff.staff || [], promotions: promotions.promotions || [] });
      setAnalytics(analyticsData);
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, [selected]); // eslint-disable-line react-hooks/exhaustive-deps

  async function addCategory(event) {
    event.preventDefault();
    await requestJson(`${base}/categories`, { method: "POST", body: JSON.stringify({ name: newCategory }) });
    setNewCategory(""); await load();
  }
  async function addItem(event) {
    event.preventDefault();
    await requestJson(`${base}/items`, { method: "POST", body: JSON.stringify({ ...newItem, category_id: Number(newItem.category_id), price: Number(newItem.price) }) });
    setNewItem({ title: "", category_id: "", price: "" }); await load();
  }
  async function adjust(itemId) {
    const delta = Number(stock[itemId]);
    if (!Number.isInteger(delta) || delta === 0) return;
    await requestJson(`${base}/inventory/${encodeURIComponent(itemId)}/adjust`, { method: "POST", body: JSON.stringify({ delta, reason: "Restaurant dashboard adjustment" }) });
    setStock((value) => ({ ...value, [itemId]: "" })); await load();
  }

  if (loading && !data.restaurant) return <div className="page-state">Loading restaurant management…</div>;
  if (error) return <div className="page-error" role="alert">{error} <button type="button" className="secondary-action" onClick={() => void load()}>Retry</button></div>;
  if (!restaurants.length) return <div className="page-state"><h1>Restaurant partner</h1><p>No restaurant is assigned to this account yet.</p></div>;
  return <div className="partner-management">
    <div className="page-heading"><p className="eyebrow">Restaurant partner</p><h1>Manage your restaurant</h1><p>Catalog, inventory, staff and business performance in one place.</p><select value={selected} onChange={(event) => setSelected(event.target.value)} aria-label="Restaurant"><option value="">Choose a restaurant</option>{restaurants.map((restaurant) => <option key={restaurant.subdomain} value={restaurant.subdomain}>{restaurant.name}</option>)}</select></div>
    <div className="stats-grid"><PartnerCard title="Orders"><strong>{analytics?.summary?.total_orders ?? 0}</strong><small>last {analytics?.days ?? 30} days</small></PartnerCard><PartnerCard title="Gross sales"><strong>₹{Number(analytics?.summary?.gross_sales || 0).toFixed(2)}</strong><small>persisted orders</small></PartnerCard><PartnerCard title="Average order"><strong>₹{Number(analytics?.summary?.average_order_value || 0).toFixed(2)}</strong><small>completed and open orders</small></PartnerCard></div>
    <PartnerCard title="Restaurant status"><p><strong>{data.restaurant?.name}</strong> · {data.restaurant?.operational_status} · {data.restaurant?.accepting_orders ? "Accepting orders" : "Orders paused"}</p><p>{data.restaurant?.verification_status === "approved" ? "Verified restaurant" : "Verification: " + data.restaurant?.verification_status}</p></PartnerCard>
    <div className="partner-grid"><PartnerCard title="Menu categories"><form onSubmit={addCategory} className="inline-form"><input value={newCategory} onChange={(event) => setNewCategory(event.target.value)} placeholder="New category" required /><button className="primary-action" type="submit">Add</button></form><ul>{data.categories.map((category) => <li key={category.id}>{category.name} {category.is_active ? "" : "(hidden)"}</li>)}</ul></PartnerCard>
    <PartnerCard title="Add menu item"><form onSubmit={addItem} className="stack-form"><input value={newItem.title} onChange={(event) => setNewItem({ ...newItem, title: event.target.value })} placeholder="Item name" required /><select value={newItem.category_id} onChange={(event) => setNewItem({ ...newItem, category_id: event.target.value })} required><option value="">Category</option>{data.categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</select><input type="number" min="0" step="0.01" value={newItem.price} onChange={(event) => setNewItem({ ...newItem, price: event.target.value })} placeholder="Price" required /><button className="primary-action" type="submit">Create item</button></form></PartnerCard></div>
    <PartnerCard title="Inventory"><div className="table-wrap"><table><thead><tr><th>Item</th><th>Stock</th><th>Adjustment</th><th /></tr></thead><tbody>{data.inventory.map((item) => <tr key={item.item_id}><td>{item.title}</td><td>{item.stock_quantity}</td><td><input aria-label={`Adjustment for ${item.title}`} value={stock[item.item_id] || ""} onChange={(event) => setStock({ ...stock, [item.item_id]: event.target.value })} type="number" /></td><td><button className="secondary-action" type="button" onClick={() => void adjust(item.item_id)}>Apply</button></td></tr>)}</tbody></table></div><p className="muted">Inventory updates are server-validated and cannot reduce stock below zero.</p></PartnerCard>
    <div className="partner-grid"><PartnerCard title="Staff"><ul>{data.staff.map((member) => <li key={member.id}>{member.email} · {member.role}</li>)}</ul>{!data.staff.length && <p>No staff members yet.</p>}</PartnerCard><PartnerCard title="Promotions"><ul>{data.promotions.map((promotion) => <li key={promotion.id}>{promotion.code} · {promotion.is_active ? "active" : "draft"}</li>)}</ul>{!data.promotions.length && <p>No restaurant promotions yet.</p>}</PartnerCard></div>
  </div>;
}
