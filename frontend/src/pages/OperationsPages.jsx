import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { apiRequest } from "../auth/auth";
import { OrderStatus } from "./CustomerPages";
import { ExpandableText } from "./CustomerOperationsPages";

function messageFrom(data, fallback) {
  const detail = data?.detail;
  return typeof detail === "string" ? detail : detail?.message || fallback;
}

async function requestJson(path, options) {
  const response = await apiRequest(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(messageFrom(data, "The request could not be completed."));
  return data;
}

async function fetchRestaurantOperations(subdomain) {
  const query = `subdomain=${encodeURIComponent(subdomain)}`;
  const [orderData, statsData] = await Promise.all([
    requestJson(`/api/operations/restaurant/orders?${query}`),
    requestJson(`/api/operations/restaurant/stats?${query}`),
  ]);
  return { orderData, statsData };
}

function StoreSubstitutionPanel({ order, subdomain }) {
  const [items, setItems] = useState([]);
  const [catalog, setCatalog] = useState([]);
  const [selection, setSelection] = useState({});
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      const [substitutionData, catalogData] = await Promise.all([
        requestJson(`/api/operations/restaurant/orders/${encodeURIComponent(order.order_id)}/substitutions?subdomain=${encodeURIComponent(subdomain)}`),
        requestJson(`/menu-api/?subdomain=${encodeURIComponent(subdomain)}`),
      ]);
      setItems(substitutionData.items || []);
      setCatalog((catalogData.items || []).filter((item) => item.is_available !== false));
    } catch (loadError) { setError(loadError.message || "Substitution data is unavailable."); }
    finally { setLoading(false); }
  }, [order.order_id, subdomain]);
  useEffect(() => {
    const timer = setTimeout(() => { void load(); }, 0);
    return () => clearTimeout(timer);
  }, [load]);
  async function propose(item) {
    const substitute = selection[item.order_item_id];
    if (!substitute) return;
    setPending(String(item.order_item_id)); setError("");
    try {
      await requestJson(`/api/operations/restaurant/orders/${encodeURIComponent(order.order_id)}/substitutions/${item.order_item_id}/propose?subdomain=${encodeURIComponent(subdomain)}`, { method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey() }, body: JSON.stringify({ substitute_item_id: substitute, quantity: Number(item.quantity || 1) }) });
      await load();
    } catch (actionError) { setError(actionError.message || "The substitution proposal could not be saved."); }
    finally { setPending(""); }
  }
  if (loading) return <p role="status">Loading substitution options...</p>;
  if (error) return <div><p className="page-error" role="alert">{error}</p><button className="text-action" type="button" onClick={() => { setLoading(true); void load(); }}>Try again</button></div>;
  const actionable = items.filter((item) => item.substitution_status === "none" || item.substitution_status === "unavailable");
  if (!actionable.length) return <p className="ops-substitution-status">No items require a substitution decision.</p>;
  return <div className="ops-substitution-panel"><p className="eyebrow">SUBSTITUTIONS</p>{actionable.map((item) => <div className="ops-substitution-row" key={item.order_item_id}><span>{item.title} · {item.quantity || 1} × ₹{Number(item.base_price || item.unit_price || 0).toFixed(2)}</span><select aria-label={`Replacement for ${item.title}`} value={selection[item.order_item_id] || ""} onChange={(event) => setSelection((current) => ({ ...current, [item.order_item_id]: event.target.value }))}><option value="">Choose replacement</option>{catalog.filter((candidate) => String(candidate.id) !== String(item.original_item_id)).map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.title} · ₹{Number(candidate.price || candidate.base_price || 0).toFixed(2)}</option>)}</select><button className="primary-action" type="button" disabled={!selection[item.order_item_id] || pending === String(item.order_item_id)} onClick={() => propose(item)}>{pending === String(item.order_item_id) ? "Saving..." : "Propose"}</button></div>)}</div>;
}

async function fetchDeliveryOperations() {
  const [orderData, statsData, profileData] = await Promise.all([
    requestJson("/api/operations/delivery/orders"),
    requestJson("/api/operations/delivery/stats"),
    requestJson("/api/operations/delivery/profile"),
  ]);
  return { orderData, statsData, profileData };
}

async function fetchCampaignOperations() {
  const [campaignData, statsData, orderData] = await Promise.all([
    requestJson("/api/operations/admin/campaigns"),
    requestJson("/api/operations/admin/stats"),
    requestJson("/api/operations/admin/orders?limit=20"),
  ]);
  return { campaignData, statsData, orderData };
}

function idempotencyKey() {
  const uuid = globalThis.crypto?.randomUUID?.();
  return `ops:${uuid || `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;
}

function OperationsHeading({ kicker, title, description, onRefresh, loading }) {
  return (
    <div className="page-heading ops-heading">
      <p className="eyebrow">{kicker}</p>
      <h1>{title}</h1>
      <p>{description}</p>
      <button className="secondary-action" type="button" onClick={onRefresh} disabled={loading}>
        <RefreshCw size={15} /> Refresh
      </button>
    </div>
  );
}

function ErrorNotice({ error }) {
  return error ? <div className="page-error" role="alert">{error}</div> : null;
}

function statusActions(order, actions) {
  const status = String(order.status || "").toLowerCase();
  if (status === "confirmed") {
    return [
      ["preparing", "Start preparing"],
      ["rejected", "Reject order"],
    ].map(([target, label]) => (
      <button key={target} className={target === "rejected" ? "text-action" : "primary-action"} type="button" onClick={() => actions(order, target)}>{label}</button>
    ));
  }
  if (status === "preparing") {
    return <button className="primary-action" type="button" onClick={() => actions(order, "ready_for_pickup")}>Ready for pickup</button>;
  }
  return null;
}

export function RestaurantOperationsPage({ user }) {
  const scopes = (user?.roles || [])
    .filter((entry) => entry.role === "restaurant_partner" && entry.restaurant_subdomain)
    .map((entry) => entry.restaurant_subdomain);
  const [subdomain, setSubdomain] = useState(scopes[0] || "");
  const [orders, setOrders] = useState([]);
  const [stats, setStats] = useState(null);
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    if (!subdomain) return;
    try {
      const { orderData, statsData } = await fetchRestaurantOperations(subdomain);
      const reportData = await requestJson(`/api/operations/restaurant/report?subdomain=${encodeURIComponent(subdomain)}`).catch(() => null);
      setOrders(orderData.orders || []);
      setStats(statsData);
      setReport(reportData);
    } catch (loadError) {
      setError(loadError.message || "Restaurant orders are unavailable.");
    } finally {
      setLoading(false);
    }
  }, [subdomain]);

  const refresh = useCallback(() => {
    setLoading(true);
    setError("");
    void load();
  }, [load]);

  useEffect(() => {
    if (!subdomain) return undefined;
    let active = true;
    fetchRestaurantOperations(subdomain)
      .then(({ orderData, statsData }) => {
        if (!active) return;
        setOrders(orderData.orders || []);
        setStats(statsData);
        void requestJson(`/api/operations/restaurant/report?subdomain=${encodeURIComponent(subdomain)}`).then(setReport).catch(() => setReport(null));
      })
      .catch((loadError) => {
        if (active) setError(loadError.message || "Restaurant orders are unavailable.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [subdomain]);

  async function transition(order, target) {
    setPending(order.order_id);
    setError("");
    try {
      await requestJson(
        `/api/operations/restaurant/orders/${encodeURIComponent(order.order_id)}/transition?subdomain=${encodeURIComponent(subdomain)}`,
        {
          method: "POST",
          headers: { "Idempotency-Key": idempotencyKey() },
          body: JSON.stringify({ status: target }),
        },
      );
      await load();
    } catch (actionError) {
      setError(actionError.message || "The order status could not be changed.");
    } finally {
      setPending("");
    }
  }

  return (
    <section className="ops-page">
      <OperationsHeading kicker="RESTAURANT OPERATIONS" title="Fulfilment dashboard" description="Review orders for your assigned restaurant and record verified preparation milestones." onRefresh={refresh} loading={loading || !subdomain} />
      {scopes.length > 1 && <label className="ops-scope-picker">Restaurant<select value={subdomain} onChange={(event) => { setLoading(true); setError(""); setSubdomain(event.target.value); }}>{scopes.map((scope) => <option key={scope} value={scope}>{scope}</option>)}</select></label>}
      <ErrorNotice error={error} />
      {stats && <div className="ops-metrics"><article><strong>{stats.total_orders}</strong><span>Total orders</span></article>{Object.entries(stats.by_status || {}).map(([key, value]) => <article key={key}><strong>{value}</strong><span>{key.replaceAll("_", " ")}</span></article>)}</div>}
      {report && <section className="ops-order-card"><h2>{report.business_type === "grocery" ? "Store performance" : "Business performance"}</h2><div className="ops-metrics"><article><strong>₹{Number(report.sales?.completed_gross || 0).toFixed(2)}</strong><span>Completed gross sales</span></article><article><strong>₹{Number(report.financials?.net_earnings || 0).toFixed(2)}</strong><span>Net earnings</span></article><article><strong>₹{Number(report.financials?.commission || 0).toFixed(2)}</strong><span>Commission</span></article><article><strong>{report.inventory?.available_products ?? 0}/{report.inventory?.total_products ?? 0}</strong><span>Available products</span></article></div><h3>Top products</h3>{(report.products || []).map((product) => <p key={product.title}>{product.title} · {product.units_sold} sold · ₹{Number(product.gross_sales).toFixed(2)}</p>)}<h3>Settlements</h3>{(report.financials?.settlements || []).map((settlement) => <p key={settlement.id}>Settlement {settlement.id} · {settlement.status} · ₹{settlement.amount}</p>)}</section>}
      {!subdomain ? <p className="ops-empty">No restaurant is assigned to this account.</p> : loading ? <p role="status">Loading restaurant orders…</p> : orders.length ? <div className="ops-order-list">{orders.map((order) => <article className="ops-order-card" key={order.order_id}><div className="ops-order-title"><div><p className="eyebrow">{order.restaurant_name}</p><strong>{order.order_id}</strong></div><OrderStatus status={order.status} /></div><p>{order.total_items} item(s) · ₹{Number(order.final_total).toFixed(2)} · {order.created_at ? new Date(order.created_at).toLocaleString() : "Time unavailable"}</p>{order.delivery_address && <p>Deliver to {order.delivery_address.recipient_name}, {order.delivery_address.city}</p>}<div className="ops-order-actions">{pending === order.order_id ? <span role="status">Updating…</span> : statusActions(order, transition)}</div>{order.substitution_preference !== "reject" && <StoreSubstitutionPanel order={order} subdomain={subdomain} />}</article>)}</div> : !error && <p className="ops-empty">No orders are currently assigned to this restaurant.</p>}
    </section>
  );
}

export function DeliveryOperationsPage() {
  const [orders, setOrders] = useState([]);
  const [stats, setStats] = useState({ active: 0, delivered: 0, total: 0 });
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const [profile, setProfile] = useState(null);
  const [profileForm, setProfileForm] = useState({ phone: "", vehicle_type: "bike" });
  const [otp, setOtp] = useState("");
  const [otpOrder, setOtpOrder] = useState("");
  const [history, setHistory] = useState([]);

  const load = useCallback(async () => {
    try {
      const { orderData, statsData, profileData } = await fetchDeliveryOperations();
      const historyData = await requestJson("/api/operations/delivery/history");
      setOrders(orderData.orders || []);
      setHistory(historyData.orders || []);
      setStats(statsData);
      setProfile(profileData.profile);
      if (profileData.profile) setProfileForm({ phone: profileData.profile.phone || "", vehicle_type: profileData.profile.vehicle_type || "bike" });
    } catch (loadError) {
      setError(loadError.message || "Delivery tasks are unavailable.");
    } finally {
      setLoading(false);
    }
  }, []);

  const refresh = useCallback(() => {
    setLoading(true);
    setError("");
    void load();
  }, [load]);

  useEffect(() => {
    let active = true;
    fetchDeliveryOperations()
      .then(({ orderData, statsData, profileData }) => {
        if (!active) return;
        setOrders(orderData.orders || []);
        setStats(statsData);
        setProfile(profileData.profile);
        void requestJson("/api/operations/delivery/history").then((result) => { if (active) setHistory(result.orders || []); }).catch(() => {});
      })
      .catch((loadError) => {
        if (active) setError(loadError.message || "Delivery tasks are unavailable.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  async function transition(order, action) {
    setPending(order.order_id);
    setError("");
    const claimOrAccept = action === "claim" || action === "accept";
    const endpoint = action === "claim"
      ? "claim"
      : action === "accept"
        ? "accept"
        : action === "failed_delivery"
          ? "fail"
        : "transition";
    try {
      await requestJson(
        `/api/operations/delivery/orders/${encodeURIComponent(order.order_id)}/${endpoint}`,
        {
          method: "POST",
          headers: { "Idempotency-Key": idempotencyKey() },
          ...(claimOrAccept ? {} : { body: JSON.stringify(action === "failed_delivery" ? { reason: "other", note: "Reported from delivery dashboard" } : { status: action }) }),
        },
      );
      await load();
    } catch (actionError) {
      setError(actionError.message || "The delivery status could not be changed.");
    } finally {
      setPending("");
    }
  }

  function actions(order) {
    if (order.available_to_claim) return <button className="primary-action" type="button" onClick={() => transition(order, "claim")}>Claim delivery</button>;
    if (order.status === "assigned_to_delivery") return <button className="primary-action" type="button" onClick={() => transition(order, "accept")}>Accept delivery</button>;
    if (order.status === "delivery_accepted") return <button className="primary-action" type="button" onClick={() => transition(order, "picked_up")}>Mark picked up</button>;
    if (order.status === "picked_up") return <button className="primary-action" type="button" onClick={() => transition(order, "out_for_delivery")}>Start delivery</button>;
    if (order.status === "out_for_delivery") return <><button className="text-action" type="button" onClick={() => transition(order, "failed_delivery")}>Report failed delivery</button>{otpOrder === order.order_id ? <><input aria-label="Delivery OTP" inputMode="numeric" maxLength={6} value={otp} onChange={(event) => setOtp(event.target.value)} placeholder="6-digit OTP" /><button className="primary-action" type="button" onClick={() => completeWithOtp(order.order_id)}>Verify delivery</button></> : <button className="primary-action" type="button" onClick={() => requestOtp(order.order_id)}>Request customer OTP</button>}</>;
    return null;
  }

  async function saveProfile(event) {
    event.preventDefault();
    try {
      const data = await requestJson("/api/operations/delivery/profile", { method: "PUT", body: JSON.stringify(profileForm) });
      setProfile(data.profile);
    } catch (saveError) { setError(saveError.message || "Profile could not be saved."); }
  }

  async function requestOtp(orderId) {
    try {
      const data = await requestJson(`/api/operations/orders/${encodeURIComponent(orderId)}/delivery-proof/otp`, { method: "POST" });
      setOtpOrder(orderId); setOtp(data.otp || "");
    } catch (otpError) { setError(otpError.message || "The delivery OTP could not be generated."); }
  }

  async function completeWithOtp(orderId) {
    try {
      await requestJson(`/api/operations/delivery/orders/${encodeURIComponent(orderId)}/complete`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey() }, body: JSON.stringify({ otp }) });
      setOtp(""); setOtpOrder(""); await load();
    } catch (completeError) { setError(completeError.message || "Delivery proof could not be verified."); }
  }

  return (
    <section className="ops-page">
      <OperationsHeading kicker="DELIVERY OPERATIONS" title="Delivery dashboard" description="Claim eligible pickups and update only the delivery milestones assigned to you." onRefresh={refresh} loading={loading} />
      <form className="ops-profile-form" onSubmit={saveProfile}><strong>Partner profile</strong><input aria-label="Delivery phone" placeholder="Phone" value={profileForm.phone} onChange={(event) => setProfileForm({ ...profileForm, phone: event.target.value })} /><select aria-label="Vehicle type" value={profileForm.vehicle_type} onChange={(event) => setProfileForm({ ...profileForm, vehicle_type: event.target.value })}><option value="bike">Bike</option><option value="scooter">Scooter</option><option value="car">Car</option><option value="cycle">Cycle</option><option value="other">Other</option></select><span>{profile?.status || "Not registered"}</span><button className="secondary-action" type="submit">Save profile</button></form>
      <div className="ops-metrics"><article><strong>{stats.active}</strong><span>Active assignments</span></article><article><strong>{stats.delivered}</strong><span>Delivered</span></article><article><strong>{stats.total}</strong><span>Total assignments</span></article></div>
      <ErrorNotice error={error} />
      {loading ? <p role="status">Loading delivery tasks…</p> : orders.length ? <div className="ops-order-list">{orders.map((order) => <article className="ops-order-card" key={order.order_id}><div className="ops-order-title"><div><p className="eyebrow">{order.restaurant_name}</p><strong>{order.order_id}</strong></div><OrderStatus status={order.status} /></div><p>{order.total_items} item(s) · ₹{Number(order.final_total).toFixed(2)}</p>{order.available_to_claim ? <p>Pickup and delivery details are shown after claiming this order.</p> : order.delivery_address && <address>{order.delivery_address.recipient_name}<br />{order.delivery_address.house_building}, {order.delivery_address.street_locality}<br />{order.delivery_address.city}, {order.delivery_address.state} {order.delivery_address.postal_code}<br />{order.delivery_address.phone}</address>}<div className="ops-order-actions">{pending === order.order_id ? <span role="status">Updating…</span> : actions(order)}</div></article>)}</div> : !error && <p className="ops-empty">No eligible or assigned deliveries right now.</p>}
      <h2>Delivery history</h2>{history.map((order) => <article className="ops-order-card" key={order.order_id}><strong>{order.order_id}</strong><p>{order.delivery_assignment_status?.replaceAll("_", " ")} · {order.status?.replaceAll("_", " ")}</p><p>{order.created_at ? new Date(order.created_at).toLocaleString() : ""}</p></article>)}
    </section>
  );
}

export function AdministratorOperationsPage() {
  const [data, setData] = useState(null);
  const [health, setHealth] = useState(null);
  const [support, setSupport] = useState([]);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      const [stats, orders, delivery, notifications, requests] = await Promise.all([
        requestJson("/api/operations/admin/stats"), requestJson("/api/operations/admin/orders?limit=100"),
        requestJson("/api/operations/admin/delivery/partners"), requestJson("/api/notifications/admin/delivery-health"),
        requestJson("/api/support/admin?limit=100"),
      ]);
      setData({ stats, orders: orders.orders || [], delivery: delivery.partners || [] });
      setHealth(notifications.delivery); setSupport(requests.requests || []);
    } catch (cause) { setError(cause.message || "Administrator operations are unavailable."); }
  }, []);
  useEffect(() => { const timer = setTimeout(() => { void load(); }, 0); return () => clearTimeout(timer); }, [load]);
  const [supportNotice, setSupportNotice] = useState("");
  const statusLabel = { open: "Submitted", in_review: "In progress", resolved: "Resolved", closed: "Closed" };
  const nextLabel = { in_review: "In progress", resolved: "Resolved", closed: "Closed" };

  async function updateSupportStatus(item, status) {
    setSupportNotice("");
    setError("");
    const label = nextLabel[status] || statusLabel[status] || status;
    const notes = window.prompt(
      `Status update → ${label}\n\nEnter the customer-visible response for this status change (required). Cancel to abort without changing status.`,
      item.resolution_notes || "",
    );
    if (notes === null) {
      setSupportNotice("Status update canceled. No changes were saved.");
      return;
    }
    if (!notes.trim() || notes.trim().length < 3) {
      setError("A customer-visible response of at least 3 characters is required for status updates.");
      return;
    }
    try {
      const result = await requestJson(`/api/support/admin/${encodeURIComponent(item.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ status, resolution_notes: notes.trim() }),
      });
      setSupport((items) => items.map((current) => (current.id === item.id ? { ...current, ...result.request } : current)));
      setSupportNotice(`Status updated to ${label}.`);
    } catch (cause) {
      setError(cause.message || "Support request could not be updated.");
    }
  }

  async function addInternalNote(item) {
    setSupportNotice("");
    setError("");
    const note = window.prompt(
      `Internal note (admin only)\n\nThis does not change status (${statusLabel[item.status] || item.status}) and is never shown to the customer. Cancel to abort.`,
      "",
    );
    if (note === null) {
      setSupportNotice("Internal note canceled. No changes were saved.");
      return;
    }
    if (!note.trim()) {
      setError("Internal note was empty. Nothing was saved.");
      return;
    }
    try {
      const result = await requestJson(`/api/support/admin/${encodeURIComponent(item.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ internal_note: note.trim() }),
      });
      setSupport((items) => items.map((current) => (current.id === item.id ? { ...current, ...result.request } : current)));
      setSupportNotice("Internal note saved. Status unchanged.");
    } catch (cause) {
      setError(cause.message || "Internal note could not be saved.");
    }
  }

  return <section className="ops-page"><OperationsHeading kicker="ADMINISTRATION" title="Platform operations" description="Review persisted orders, delivery activity, support workload, and notification delivery health." onRefresh={load} loading={!data} /><ErrorNotice error={error}/>
    {supportNotice && <p className="support-notice" role="status">{supportNotice}</p>}
    {data && <><div className="ops-metrics">{Object.entries(data.stats || {}).filter(([, value]) => typeof value === "number").map(([key, value]) => <article key={key}><strong>{value}</strong><span>{key.replaceAll("_", " ")}</span></article>)}<article><strong>{data.delivery.length}</strong><span>Delivery partners</span></article><article><strong>{support.filter((item) => ["open", "in_review"].includes(item.status)).length}</strong><span>Open support requests</span></article></div><h2>Recent platform orders</h2>{data.orders.map((order) => <article className="ops-order-card" key={order.order_id}><strong>{order.order_id}</strong><p>{order.restaurant_name} · {order.status} · ₹{Number(order.final_total || 0).toFixed(2)}</p></article>)}</>}
    {health && <section className="ops-order-card"><h2>Notification delivery</h2><p>Pending {health.pending} · Sent {health.sent} · Failed {health.failed} · Skipped {health.skipped}</p></section>}
    <h2>Customer support queue</h2>
    {support.map((item) => (
      <article className="ops-order-card support-admin-card" key={item.id}>
        <p className="eyebrow">{item.customer_reference} · {statusLabel[item.status] || item.status} · {item.category?.replaceAll("_", " ")}</p>
        <h3 className="support-admin-subject">{item.subject}</h3>
        <ExpandableText text={item.description} className="support-admin-description" />
        <p>{item.order_id ? `Order ${item.order_id}` : "Account request"}</p>
        {item.resolution_notes && (
          <div className="support-resolution">
            <strong>Customer response:</strong>
            <ExpandableText text={item.resolution_notes} />
          </div>
        )}
        <div className="support-admin-history">
          {(item.history || []).map((event, index) => (
            <p key={`${event.created_at}-${index}`}>
              {event.action}: {event.from_status || "new"} → {event.to_status}
              {event.note ? ` · ${event.note}` : ""}
              {event.actor_role ? ` (${event.actor_role})` : ""}
            </p>
          ))}
        </div>
        <div className="ops-order-actions">
          {item.status === "open" && (
            <button className="primary-action" type="button" onClick={() => void updateSupportStatus(item, "in_review")}>
              Mark in progress
            </button>
          )}
          {["open", "in_review"].includes(item.status) && (
            <button className="secondary-action" type="button" onClick={() => void updateSupportStatus(item, "resolved")}>
              Resolve
            </button>
          )}
          {item.status === "resolved" && (
            <button className="secondary-action" type="button" onClick={() => void updateSupportStatus(item, "closed")}>
              Close
            </button>
          )}
          {item.status === "closed" && (
            <button className="secondary-action" type="button" onClick={() => void updateSupportStatus(item, "in_review")}>
              Reopen
            </button>
          )}
          <button className="text-action" type="button" onClick={() => void addInternalNote(item)}>
            Add internal note
          </button>
        </div>
      </article>
    ))}
    <p><a className="secondary-action" href="/ops/admin/financials">Payment, refund, and settlement operations</a></p>
  </section>;
}

const EMPTY_CAMPAIGN = {
  code: "",
  description: "",
  promotion_type: "percentage",
  amount: "",
  owner_type: "platform",
  restaurant_subdomain: "",
  starts_at: "",
  ends_at: "",
  min_order_value: "0",
  max_discount: "",
  max_redemptions: "",
  per_customer_limit: "",
  first_order_only: false,
};

function campaignPayload(form) {
  const optionalNumber = (value) => value === "" ? null : Number(value);
  const optionalDate = (value) => value === "" ? null : new Date(value).toISOString();
  return {
    ...form,
    amount: Number(form.amount),
    min_order_value: Number(form.min_order_value || 0),
    max_discount: optionalNumber(form.max_discount),
    max_redemptions: optionalNumber(form.max_redemptions),
    per_customer_limit: optionalNumber(form.per_customer_limit),
    restaurant_subdomain: form.owner_type === "restaurant" ? form.restaurant_subdomain.trim() : null,
    starts_at: optionalDate(form.starts_at),
    ends_at: optionalDate(form.ends_at),
  };
}

export function CampaignAdminPage() {
  const [campaigns, setCampaigns] = useState([]);
  const [orders, setOrders] = useState([]);
  const [audit, setAudit] = useState([]);
  const [stats, setStats] = useState({ orders: 0, campaigns: 0, redemptions: 0 });
  const [form, setForm] = useState(EMPTY_CAMPAIGN);
  const [editingId, setEditingId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const { campaignData, statsData, orderData } = await fetchCampaignOperations();
      setCampaigns(campaignData.campaigns || []);
      setAudit(campaignData.audit || []);
      setOrders(orderData.orders || []);
      setStats(statsData);
    } catch (loadError) {
      setError(loadError.message || "Campaign administration is unavailable.");
    } finally {
      setLoading(false);
    }
  }, []);

  const refresh = useCallback(() => {
    setLoading(true);
    setError("");
    void load();
  }, [load]);

  useEffect(() => {
    let active = true;
    fetchCampaignOperations()
      .then(({ campaignData, statsData, orderData }) => {
        if (!active) return;
        setCampaigns(campaignData.campaigns || []);
        setAudit(campaignData.audit || []);
        setOrders(orderData.orders || []);
        setStats(statsData);
      })
      .catch((loadError) => {
        if (active) setError(loadError.message || "Campaign administration is unavailable.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  function updateForm(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  function editCampaign(campaign) {
    setEditingId(campaign.id);
    setForm({
      ...EMPTY_CAMPAIGN,
      ...campaign,
      amount: campaign.amount,
      min_order_value: campaign.min_order_value,
      max_discount: campaign.max_discount || "",
      max_redemptions: campaign.max_redemptions || "",
      per_customer_limit: campaign.per_customer_limit || "",
      starts_at: campaign.starts_at ? campaign.starts_at.slice(0, 16) : "",
      ends_at: campaign.ends_at ? campaign.ends_at.slice(0, 16) : "",
    });
  }

  async function saveCampaign(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    const payload = campaignPayload(form);
    if (editingId) delete payload.is_active;
    try {
      await requestJson(
        editingId
          ? `/api/operations/admin/campaigns/${editingId}`
          : "/api/operations/admin/campaigns",
        {
          method: editingId ? "PATCH" : "POST",
          body: JSON.stringify(payload),
        },
      );
      setEditingId(null);
      setForm(EMPTY_CAMPAIGN);
      await load();
    } catch (saveError) {
      setError(saveError.message || "Campaign could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  async function toggleCampaign(campaign) {
    setError("");
    try {
      await requestJson(`/api/operations/admin/campaigns/${campaign.id}/activation`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !campaign.is_active }),
      });
      await load();
    } catch (activationError) {
      setError(activationError.message || "Campaign activation could not be changed.");
    }
  }

  return (
    <section className="ops-page campaign-admin-page">
      <OperationsHeading kicker="ADMINISTRATION" title="Campaign management" description="Configure coupon terms, schedule campaigns, and review the mutation audit trail." onRefresh={refresh} loading={loading} />
      <p><a className="secondary-action" href="/ops/admin/delivery-zones">Manage delivery zones</a></p>
      <div className="ops-metrics"><article><strong>{stats.orders}</strong><span>Orders</span></article><article><strong>₹{Number(stats.order_value || 0).toFixed(2)}</strong><span>Recorded order value</span></article><article><strong>{stats.campaigns}</strong><span>Campaigns</span></article><article><strong>{stats.redemptions}</strong><span>Redemptions</span></article></div>
      <ErrorNotice error={error} />
      <section className="ops-section"><h2>Platform orders</h2>{orders.length ? <div className="ops-order-list">{orders.map((order) => <article className="ops-order-card ops-order-title" key={order.order_id}><div><p className="eyebrow">{order.restaurant_name}</p><strong>{order.order_id}</strong><p>{order.created_at ? new Date(order.created_at).toLocaleString() : "Time unavailable"} · {order.total_items} item(s) · ₹{Number(order.final_total).toFixed(2)}</p></div><OrderStatus status={order.status} /></article>)}</div> : !loading && <p className="ops-empty">No platform orders are available.</p>}</section>
      <form className="campaign-form" onSubmit={saveCampaign}>
        <h2>{editingId ? "Edit campaign" : "Create campaign"}</h2>
        <div className="campaign-form-grid">
          <label>Coupon code<input required maxLength={64} value={form.code} onChange={(event) => updateForm("code", event.target.value.toUpperCase())} /></label>
          <label>Description<input required maxLength={2000} value={form.description} onChange={(event) => updateForm("description", event.target.value)} /></label>
          <label>Discount type<select value={form.promotion_type} onChange={(event) => updateForm("promotion_type", event.target.value)}><option value="percentage">Percentage</option><option value="flat">Flat amount</option><option value="free_delivery">Free delivery (inactive only)</option></select></label>
          <label>Discount amount<input required type="number" min="0" step="0.01" value={form.amount} onChange={(event) => updateForm("amount", event.target.value)} /></label>
          <label>Campaign scope<select value={form.owner_type} onChange={(event) => updateForm("owner_type", event.target.value)}><option value="platform">Platform</option><option value="restaurant">Restaurant</option></select></label>
          {form.owner_type === "restaurant" && <label>Restaurant subdomain<input required value={form.restaurant_subdomain || ""} onChange={(event) => updateForm("restaurant_subdomain", event.target.value)} /></label>}
          <label>Starts at<input type="datetime-local" value={form.starts_at || ""} onChange={(event) => updateForm("starts_at", event.target.value)} /></label>
          <label>Ends at<input type="datetime-local" value={form.ends_at || ""} onChange={(event) => updateForm("ends_at", event.target.value)} /></label>
          <label>Minimum order value<input type="number" min="0" step="0.01" value={form.min_order_value} onChange={(event) => updateForm("min_order_value", event.target.value)} /></label>
          <label>Maximum discount<input type="number" min="0" step="0.01" value={form.max_discount} onChange={(event) => updateForm("max_discount", event.target.value)} /></label>
          <label>Global redemption limit<input type="number" min="1" step="1" value={form.max_redemptions} onChange={(event) => updateForm("max_redemptions", event.target.value)} /></label>
          <label>Per-customer limit<input type="number" min="1" step="1" value={form.per_customer_limit} onChange={(event) => updateForm("per_customer_limit", event.target.value)} /></label>
          <label className="campaign-checkbox"><input type="checkbox" checked={Boolean(form.first_order_only)} onChange={(event) => updateForm("first_order_only", event.target.checked)} />First order only</label>
        </div>
        <div className="ops-order-actions"><button className="primary-action" type="submit" disabled={saving}>{saving ? "Saving…" : editingId ? "Save changes" : "Create inactive campaign"}</button>{editingId && <button className="secondary-action" type="button" onClick={() => { setEditingId(null); setForm(EMPTY_CAMPAIGN); }}>Cancel edit</button>}</div>
      </form>
      <section className="ops-section"><h2>Campaigns</h2>{loading ? <p role="status">Loading campaigns…</p> : campaigns.length ? <div className="ops-order-list">{campaigns.map((campaign) => <article className="ops-order-card" key={campaign.id}><div className="ops-order-title"><div><p className="eyebrow">{campaign.owner_type}{campaign.restaurant_subdomain ? ` · ${campaign.restaurant_subdomain}` : ""}</p><strong>{campaign.code}</strong></div><span className={`campaign-state${campaign.is_active ? " is-active" : ""}`}>{campaign.is_active ? "Active" : "Inactive"}</span></div><p>{campaign.description}</p><p>{campaign.promotion_type}: {campaign.amount} · minimum {campaign.min_order_value} · redemptions {Object.values(campaign.redemptions || {}).reduce((sum, count) => sum + count, 0)}</p><p>Valid {campaign.starts_at ? new Date(campaign.starts_at).toLocaleString() : "any time"} – {campaign.ends_at ? new Date(campaign.ends_at).toLocaleString() : "no end date"}</p><div className="ops-order-actions"><button className="secondary-action" type="button" onClick={() => editCampaign(campaign)}>Edit</button><button className="primary-action" type="button" onClick={() => void toggleCampaign(campaign)}>{campaign.is_active ? "Deactivate" : "Activate"}</button></div></article>)}</div> : !error && <p className="ops-empty">No campaigns exist yet.</p>}</section>
      <section className="ops-section"><h2>Recent campaign audit</h2>{audit.length ? <ul className="campaign-audit-list">{audit.map((entry) => <li key={entry.id}><span>{entry.action} campaign {entry.promotion_id ?? "removed"}</span><small>{new Date(entry.created_at).toLocaleString()}</small></li>)}</ul> : <p className="ops-empty">No campaign changes recorded.</p>}</section>
    </section>
  );
}

const EMPTY_ZONE = { name: "", postal_codes: "", is_active: true };

export function DeliveryZoneAdminPage() {
  const [zones, setZones] = useState([]);
  const [partners, setPartners] = useState([]);
  const [failedOrders, setFailedOrders] = useState([]);
  const [form, setForm] = useState(EMPTY_ZONE);
  const [editingId, setEditingId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const [zoneData, partnerData, orderData] = await Promise.all([
        requestJson("/api/operations/admin/delivery/zones"),
        requestJson("/api/operations/admin/delivery/partners"),
        requestJson("/api/operations/admin/orders?limit=100"),
      ]);
      setZones(zoneData.zones || []);
      setPartners(partnerData.partners || []);
      setFailedOrders((orderData.orders || []).filter((order) => order.status === "failed_delivery"));
      setError("");
    } catch (loadError) { setError(loadError.message || "Delivery zones are unavailable."); }
    finally { setLoading(false); }
  }, []);

  async function recoverFailedOrder(orderId) {
    setError(""); setNotice("");
    try {
      const result = await requestJson(`/api/operations/admin/delivery/orders/${encodeURIComponent(orderId)}/reassign`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey() },
        body: JSON.stringify({ reason: "administrator_recovery" }),
      });
      if (!result.reassigned) throw new Error("No eligible replacement delivery partner is online.");
      setNotice(`Replacement delivery partner assigned for ${orderId}.`);
      await load();
    } catch (recoveryError) { setError(recoveryError.message || "The failed delivery could not be recovered."); }
  }

  useEffect(() => {
    queueMicrotask(() => { void load(); });
  }, [load]);

  async function save(event) {
    event.preventDefault(); setSaving(true); setError(""); setNotice("");
    const payload = { name: form.name.trim(), postal_codes: form.postal_codes.split(/[\s,;]+/).map((item) => item.trim()).filter(Boolean), is_active: form.is_active };
    try {
      await requestJson(editingId ? `/api/operations/admin/delivery/zones/${editingId}` : "/api/operations/admin/delivery/zones", { method: editingId ? "PATCH" : "POST", body: JSON.stringify(payload) });
      setEditingId(null); setForm(EMPTY_ZONE); setNotice(editingId ? "Delivery zone updated." : "Delivery zone created."); await load();
    } catch (saveError) { setError(saveError.message || "Delivery zone could not be saved."); }
    finally { setSaving(false); }
  }

  async function toggle(zone) {
    setError(""); setNotice("");
    try { await requestJson(`/api/operations/admin/delivery/zones/${zone.id}`, { method: "PATCH", body: JSON.stringify({ ...zone, is_active: !zone.is_active }) }); setNotice(`Zone ${zone.is_active ? "deactivated" : "activated"}.`); await load(); }
    catch (actionError) { setError(actionError.message || "Zone status could not be changed."); }
  }

  async function assign(partner, zoneId, shouldAssign) {
    setError(""); setNotice("");
    try {
      await requestJson(`/api/operations/admin/delivery/partners/${partner.user_id}/zones/${zoneId}`, { method: shouldAssign ? "POST" : "DELETE" });
      setNotice(`Zone ${shouldAssign ? "assigned to" : "removed from"} partner ${partner.user_id}.`); await load();
    } catch (actionError) { setError(actionError.message || "Partner zone assignment could not be changed."); }
  }

  return <section className="ops-page">
    <OperationsHeading kicker="ADMINISTRATION" title="Delivery zones" description="Manage postal code serviceability and the zones each delivery partner can serve." onRefresh={() => { setLoading(true); void load(); }} loading={loading} />
    <ErrorNotice error={error} />{notice && <p role="status" className="ops-success">{notice}</p>}
    <section className="ops-section"><h2>Failed deliveries</h2>{failedOrders.length ? <div className="ops-order-list">{failedOrders.map((order) => <article className="ops-order-card" key={order.order_id}><div className="ops-order-title"><strong>{order.order_id}</strong><OrderStatus status={order.status} /></div><p>{order.restaurant_name} · {order.total_items} item(s) · ₹{Number(order.final_total).toFixed(2)}</p><button className="primary-action" type="button" onClick={() => void recoverFailedOrder(order.order_id)}>Recover delivery</button></article>)}</div> : <p className="ops-empty">No failed deliveries need recovery.</p>}</section>
    <form className="campaign-form" onSubmit={save}><h2>{editingId ? "Edit delivery zone" : "Create delivery zone"}</h2><div className="campaign-form-grid">
      <label>Zone name<input required maxLength={120} value={form.name} onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))} /></label>
      <label>Postal codes (comma or space separated)<textarea required value={form.postal_codes} onChange={(event) => setForm((current) => ({ ...current, postal_codes: event.target.value }))} /></label>
      <label className="campaign-checkbox"><input type="checkbox" checked={form.is_active} onChange={(event) => setForm((current) => ({ ...current, is_active: event.target.checked }))} />Active and serviceable</label>
    </div><div className="ops-order-actions"><button className="primary-action" disabled={saving} type="submit">{saving ? "Saving…" : editingId ? "Save zone" : "Create zone"}</button>{editingId && <button className="secondary-action" type="button" onClick={() => { setEditingId(null); setForm(EMPTY_ZONE); }}>Cancel edit</button>}</div></form>
    <section className="ops-section"><h2>Zones and partner assignments</h2>{loading ? <p role="status">Loading delivery zones…</p> : zones.length ? <div className="ops-order-list">{zones.map((zone) => <article className="ops-order-card" key={zone.id}><div className="ops-order-title"><div><strong>{zone.name}</strong><p>Postal codes: {(zone.postal_codes || []).join(", ") || "None"}</p></div><span className={`campaign-state${zone.is_active ? " is-active" : ""}`}>{zone.is_active ? "Active" : "Inactive"}</span></div><div className="ops-order-actions"><button className="secondary-action" type="button" onClick={() => { setEditingId(zone.id); setForm({ name: zone.name, postal_codes: (zone.postal_codes || []).join(", "), is_active: zone.is_active }); }}>Edit</button><button className="secondary-action" type="button" onClick={() => void toggle(zone)}>{zone.is_active ? "Deactivate" : "Activate"}</button></div><h3>Partner coverage</h3>{partners.length ? partners.map((partner) => { const checked = (partner.zone_ids || []).includes(zone.id); return <label key={partner.user_id} className="campaign-checkbox"><input type="checkbox" checked={checked} disabled={!zone.is_active} onChange={(event) => void assign(partner, zone.id, event.target.checked)} />Partner {partner.user_id} · {partner.status} · {partner.is_online ? "online" : "offline"}</label>; }) : <p className="ops-empty">No delivery partners are registered.</p>}</article>)}</div> : !error && <p className="ops-empty">No delivery zones exist yet.</p>}</section>
  </section>;
}

export function FinancialAdminPage() {
  const [report, setReport] = useState({ payments: [], refunds: [], entries: [], settlements: [] });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [orderId, setOrderId] = useState("");
  const [refundAmount, setRefundAmount] = useState("");
  const [refundReason, setRefundReason] = useState("Administrator adjustment");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [status, setStatus] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const query = new URLSearchParams();
      if (fromDate) query.set("from_date", new Date(`${fromDate}T00:00:00Z`).toISOString());
      if (toDate) query.set("to_date", new Date(`${toDate}T23:59:59Z`).toISOString());
      if (status) query.set("status", status);
      setReport(await requestJson(`/api/payments/admin/financials?${query}`));
      setError("");
    } catch (loadError) { setError(loadError.message || "Financial records are unavailable."); }
    finally { setLoading(false); }
  }, [fromDate, toDate, status]);

  useEffect(() => { void load(); }, [load]);

  async function refund(event) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      await requestJson("/api/payments/admin/refunds", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify({ order_id: orderId.trim(), amount: refundAmount || null, reason: refundReason.trim() }) });
      setNotice("Refund request recorded. Its status will update when the provider confirms it.");
      setOrderId(""); setRefundAmount(""); await load();
    } catch (requestError) { setError(requestError.message || "Refund could not be requested."); }
    finally { setBusy(false); }
  }

  async function createSettlement(recipientType, recipientId) {
    setBusy(true); setError(""); setNotice("");
    try {
      await requestJson("/api/payments/admin/settlements", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify({ recipient_type: recipientType, recipient_id: recipientId }) });
      setNotice("Settlement reserved. Record the bank reference after the payout is confirmed."); await load();
    } catch (requestError) { setError(requestError.message || "Settlement could not be created."); }
    finally { setBusy(false); }
  }

  async function markPaid(settlementId) {
    const reference = window.prompt("Enter the confirmed bank transaction reference:");
    if (!reference?.trim()) return;
    setBusy(true); setError("");
    try {
      await requestJson(`/api/payments/admin/settlements/${settlementId}/paid`, { method: "POST", body: JSON.stringify({ transaction_reference: reference.trim() }) });
      setNotice("Settlement marked paid with the supplied reference."); await load();
    } catch (requestError) { setError(requestError.message || "Settlement could not be reconciled."); }
    finally { setBusy(false); }
  }

  return <section className="operations-page">
    <p className="eyebrow">FINANCIAL OPERATIONS</p><h1>Payments, refunds and settlements</h1>
    <p className="ops-copy">Provider-confirmed payment and refund status, immutable earnings entries, and administrator payout reconciliation.</p>
    {error && <div className="page-error" role="alert">{error}</div>}{notice && <div className="checkout-info-card" role="status">{notice}</div>}
    <section className="ops-section"><div className="ops-order-title"><h2>Payment transactions</h2><button className="secondary-action" type="button" onClick={() => void load()} disabled={loading}><RefreshCw size={15} /> Refresh</button></div>
      <div className="campaign-form-grid"><label>From date<input type="date" value={fromDate} onChange={(event) => setFromDate(event.target.value)} /></label><label>To date<input type="date" value={toDate} onChange={(event) => setToDate(event.target.value)} /></label><label>Payment / refund / settlement status<select value={status} onChange={(event) => setStatus(event.target.value)}><option value="">All statuses</option><option value="pending">Pending</option><option value="processing">Processing</option><option value="captured">Captured</option><option value="failed">Failed</option><option value="expired">Expired</option><option value="succeeded">Succeeded refund</option><option value="paid">Paid settlement</option></select></label></div>
      {loading ? <p role="status">Loading financial records…</p> : <div className="ops-order-list">{(report.payments || []).map((payment) => <article className="ops-order-card" key={`payment-${payment.id}`}><strong>Order {payment.order_id}</strong><p>{payment.provider} · {payment.status} · {payment.currency} {payment.amount}</p><time>{payment.created_at}</time></article>)}{!report.payments?.length && <p className="ops-empty">No payments in this date range.</p>}</div>}
    </section>
    <form className="campaign-form" onSubmit={refund}><h2>Request a refund</h2><div className="campaign-form-grid"><label>Order ID<input required value={orderId} onChange={(event) => setOrderId(event.target.value)} /></label><label>Amount (blank for remaining captured balance)<input inputMode="decimal" value={refundAmount} onChange={(event) => setRefundAmount(event.target.value)} /></label><label>Reason<input required minLength={3} maxLength={255} value={refundReason} onChange={(event) => setRefundReason(event.target.value)} /></label></div><button className="primary-action" type="submit" disabled={busy}>{busy ? "Submitting…" : "Request refund"}</button></form>
    <section className="ops-section"><h2>Refund history</h2>{(report.refunds || []).length ? <div className="ops-order-list">{report.refunds.map((refund) => <article className="ops-order-card" key={`refund-${refund.id}`}><strong>Order {refund.order_id}</strong><p>{refund.currency} {refund.amount} · {refund.status} · {refund.reason}</p></article>)}</div> : <p className="ops-empty">No refunds recorded.</p>}</section>
    <section className="ops-section"><h2>Restaurant earnings and settlement</h2>{(report.entries || []).filter((entry) => entry.recipient_type === "restaurant").length ? <div className="ops-order-list">{report.entries.filter((entry) => entry.recipient_type === "restaurant").map((entry) => <article className="ops-order-card" key={`entry-${entry.id}`}><strong>{entry.recipient_id} · Order {entry.order_id}</strong><p>{entry.type} · {entry.currency} {entry.amount}</p>{entry.settlement_id && <p>Settlement #{entry.settlement_id}</p>}</article>)}</div> : <p className="ops-empty">No restaurant earnings in this date range.</p>}</section>
    <section className="ops-section"><h2>Settlement history</h2>{(report.settlements || []).length ? <div className="ops-order-list">{report.settlements.map((settlement) => <article className="ops-order-card" key={`settlement-${settlement.id}`}><strong>#{settlement.id} · {settlement.recipient_type} {settlement.recipient_id}</strong><p>{settlement.currency} {settlement.amount} · {settlement.status}</p>{settlement.transaction_reference && <p>Reference: {settlement.transaction_reference}</p>}{settlement.status === "pending" && <button className="secondary-action" type="button" disabled={busy} onClick={() => void markPaid(settlement.id)}>Record confirmed payout</button>}</article>)}</div> : <p className="ops-empty">No settlements recorded.</p>}</section>
    <section className="ops-section"><h2>Reserve an available settlement</h2>{(() => { const accounts = new Map(); for (const entry of report.entries || []) if (["restaurant", "delivery_partner"].includes(entry.recipient_type) && !entry.settlement_id) accounts.set(`${entry.recipient_type}:${entry.recipient_id}`, { type: entry.recipient_type, id: entry.recipient_id }); return accounts.size ? <div className="ops-order-list">{[...accounts.values()].map((account) => <article className="ops-order-card" key={`${account.type}:${account.id}`}><strong>{account.type} {account.id}</strong><button className="secondary-action" type="button" disabled={busy} onClick={() => void createSettlement(account.type, account.id)}>Create settlement</button></article>)}</div> : <p className="ops-empty">No unsettled partner earnings are available in this date range.</p>; })()}</section>
  </section>;
}

export function PartnerFinancialsPage() {
  const [accounts, setAccounts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try { const data = await requestJson("/api/payments/partner/financials"); setAccounts(data.accounts || []); }
    catch (loadError) { setError(loadError.message || "Partner financials are unavailable."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  return <section className="operations-page"><p className="eyebrow">PARTNER FINANCIALS</p><h1>Earnings and settlements</h1>{error && <div className="page-error" role="alert">{error}</div>}{loading ? <p role="status">Loading partner earnings…</p> : accounts.length ? accounts.map((account) => <section className="ops-section" key={`${account.recipient_type}:${account.recipient_id}`}><h2>{account.recipient_type === "restaurant" ? "Restaurant" : "Delivery partner"} · {account.recipient_id}</h2><h3>Ledger history</h3><div className="ops-order-list">{account.entries.map((entry) => <article className="ops-order-card" key={entry.id}><strong>Order {entry.order_id}</strong><p>{entry.type} · {entry.currency} {entry.amount}</p>{entry.settlement_id && <p>Settlement #{entry.settlement_id}</p>}</article>)}{!account.entries.length && <p className="ops-empty">No earnings recorded yet.</p>}</div><h3>Settlements</h3><div className="ops-order-list">{account.settlements.map((settlement) => <article className="ops-order-card" key={settlement.id}><strong>Settlement #{settlement.id}</strong><p>{settlement.currency} {settlement.amount} · {settlement.status}</p>{settlement.transaction_reference && <p>Reference: {settlement.transaction_reference}</p>}</article>)}{!account.settlements.length && <p className="ops-empty">No settlements recorded yet.</p>}</div></section>) : null}</section>;
}
