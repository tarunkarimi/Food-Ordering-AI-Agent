import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "../auth/auth";

async function readJson(path, options) {
  const response = await apiRequest(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "The request could not be completed.");
  return data;
}

function useLoad(loader, fallback) {
  const [value, setValue] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const refresh = useCallback(async () => {
    setLoading(true); setError("");
    try { setValue(await loader()); } catch (cause) { setError(cause.message || fallback); }
    finally { setLoading(false); }
  }, [loader, fallback]);
  useEffect(() => { const timer = setTimeout(() => { void refresh(); }, 0); return () => clearTimeout(timer); }, [refresh]);
  return { value, setValue, error, loading, refresh };
}

export function CustomerNotificationsPage() {
  const loadInbox = useCallback(() => readJson("/api/notifications"), []);
  const loadPreferences = useCallback(() => readJson("/api/notifications/preferences"), []);
  const inbox = useLoad(loadInbox, "Notifications are unavailable.");
  const preferences = useLoad(loadPreferences, "Preferences are unavailable.");
  const [notice, setNotice] = useState("");
  async function save(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      await readJson("/api/notifications/preferences", { method: "PUT", body: JSON.stringify({
        in_app_enabled: form.has("in_app_enabled"), email_enabled: form.has("email_enabled"), sms_enabled: form.has("sms_enabled"),
      }) });
      setNotice("Notification preferences saved."); await preferences.refresh();
    } catch (error) { setNotice(error.message); }
  }
  async function markRead(id) {
    try { await readJson(`/api/notifications/${encodeURIComponent(id)}/read`, { method: "POST" }); await inbox.refresh(); }
    catch (error) { setNotice(error.message); }
  }
  const prefs = preferences.value?.preferences || {};
  return <section className="ops-page"><header className="page-heading"><p className="eyebrow">YOUR ACCOUNT</p><h1>Notifications</h1><p>Order and payment updates, with controls for how you receive them.</p></header>
    <form key={JSON.stringify(prefs)} className="ops-order-card" onSubmit={save}><h2>Preferences</h2>{[["in_app_enabled", "In-app notifications"], ["email_enabled", "Email"], ["sms_enabled", "SMS"]].map(([name, label]) => <label key={name} className="ops-checkbox"><input type="checkbox" name={name} defaultChecked={Boolean(prefs[name])} /> {label}</label>)}<button className="primary-action">Save preferences</button></form>
    {notice && <p role="status">{notice}</p>}{preferences.error && <p role="alert">{preferences.error}</p>}
    <h2>Notification history</h2>{inbox.loading ? <p role="status">Loading notifications…</p> : inbox.error ? <p role="alert">{inbox.error}</p> : (inbox.value?.notifications || []).map((item) => <article className="ops-order-card" key={item.id}><p className="eyebrow">{item.event_type.replaceAll("_", " ")} · {new Date(item.created_at).toLocaleString()}</p><h3>{item.title}</h3><p>{item.body}</p>{!item.is_read && <button className="text-action" onClick={() => markRead(item.id)}>Mark as read</button>}</article>)}
  </section>;
}

export function CustomerSupportPage() {
  const loadRequests = useCallback(() => readJson("/api/support"), []);
  const requests = useLoad(loadRequests, "Support requests are unavailable.");
  const [notice, setNotice] = useState("");
  async function submit(event) {
    event.preventDefault(); const formElement = event.currentTarget; const form = new FormData(formElement);
    const payload = Object.fromEntries(form.entries()); payload.order_id = payload.order_id || null;
    try {
      await readJson("/api/support", { method: "POST", headers: { "Idempotency-Key": `support:${crypto.randomUUID()}` }, body: JSON.stringify(payload) });
      formElement.reset(); setNotice("Your support request was submitted."); await requests.refresh();
    } catch (error) { setNotice(error.message); }
  }
  return <section className="ops-page"><header className="page-heading"><p className="eyebrow">CUSTOMER CARE</p><h1>Get support</h1><p>Send an order-linked request and follow its status here.</p></header>
    <form className="ops-order-card" onSubmit={submit}><label>Order ID (optional)<input name="order_id" maxLength="255" /></label><label>Issue category<select name="category"><option value="order_status">Order status</option><option value="payment_refund">Payment or refund</option><option value="delivery">Delivery</option><option value="product_quality">Product quality</option><option value="substitution">Substitution</option><option value="other">Other</option></select></label><label>Subject<input name="subject" minLength="4" maxLength="160" required /></label><label>Description<textarea name="description" minLength="10" maxLength="3000" required /></label><button className="primary-action">Submit request</button></form>
    {notice && <p role="status">{notice}</p>}<h2>Your requests</h2>{requests.loading ? <p role="status">Loading requests…</p> : requests.error ? <p role="alert">{requests.error}</p> : (requests.value?.requests || []).map((item) => <article className="ops-order-card" key={item.id}><p className="eyebrow">{item.status.replaceAll("_", " ")} · {item.category.replaceAll("_", " ")}</p><h3>{item.subject}</h3><p>{item.description}</p>{item.order_id && <p>Order {item.order_id}</p>}{item.resolution_notes && <p><strong>Resolution:</strong> {item.resolution_notes}</p>}</article>)}</section>;
}
