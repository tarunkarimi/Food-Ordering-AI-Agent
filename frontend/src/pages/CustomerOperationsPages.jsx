import { useCallback, useEffect, useMemo, useState } from "react";
import { Bell, CheckCheck } from "lucide-react";
import { apiRequest } from "../auth/auth";

async function readJson(path, options) {
  const response = await apiRequest(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((item) => item?.msg || item).filter(Boolean).join(" ")
          : detail?.message;
    throw new Error(message || "The request could not be completed.");
  }
  return data;
}

function useLoad(loader, fallback) {
  const [value, setValue] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setValue(await loader());
    } catch (cause) {
      setError(cause.message || fallback);
    } finally {
      setLoading(false);
    }
  }, [loader, fallback]);
  useEffect(() => {
    const timer = setTimeout(() => {
      void refresh();
    }, 0);
    return () => clearTimeout(timer);
  }, [refresh]);
  return { value, setValue, error, loading, refresh };
}

function humanizeEventType(eventType) {
  return String(eventType || "update")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

const DEFAULT_PREFS = {
  in_app_enabled: true,
  email_enabled: false,
  sms_enabled: false,
};

export function CustomerNotificationsPage({ navigate, onUnreadChange }) {
  const loadInbox = useCallback(() => readJson("/api/notifications?limit=50"), []);
  const loadPreferences = useCallback(
    () => readJson("/api/notifications/preferences"),
    [],
  );
  const inbox = useLoad(loadInbox, "Notifications are unavailable.");
  const preferences = useLoad(loadPreferences, "Preferences are unavailable.");
  const [notice, setNotice] = useState("");
  const [noticeTone, setNoticeTone] = useState("status");
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [markingId, setMarkingId] = useState(null);
  const [markingAll, setMarkingAll] = useState(false);
  const [draftPrefs, setDraftPrefs] = useState(DEFAULT_PREFS);

  useEffect(() => {
    if (preferences.value?.preferences) {
      setDraftPrefs({
        in_app_enabled: Boolean(preferences.value.preferences.in_app_enabled),
        email_enabled: Boolean(preferences.value.preferences.email_enabled),
        sms_enabled: Boolean(preferences.value.preferences.sms_enabled),
      });
    }
  }, [preferences.value]);

  useEffect(() => {
    if (typeof onUnreadChange === "function" && inbox.value) {
      onUnreadChange(Number(inbox.value.unread) || 0);
    }
  }, [inbox.value, onUnreadChange]);

  const notifications = inbox.value?.notifications || [];
  const unreadCount = Number(inbox.value?.unread) || 0;
  const savedPrefs = preferences.value?.preferences || DEFAULT_PREFS;
  const prefsDirty = useMemo(
    () =>
      draftPrefs.in_app_enabled !== Boolean(savedPrefs.in_app_enabled) ||
      draftPrefs.email_enabled !== Boolean(savedPrefs.email_enabled) ||
      draftPrefs.sms_enabled !== Boolean(savedPrefs.sms_enabled),
    [draftPrefs, savedPrefs],
  );

  function showNotice(message, tone = "status") {
    setNotice(message);
    setNoticeTone(tone);
  }

  async function save(event) {
    event.preventDefault();
    if (savingPrefs || !prefsDirty) return;
    setSavingPrefs(true);
    showNotice("");
    try {
      const data = await readJson("/api/notifications/preferences", {
        method: "PUT",
        body: JSON.stringify(draftPrefs),
      });
      preferences.setValue(data);
      showNotice("Notification preferences saved.");
      await inbox.refresh();
    } catch (error) {
      showNotice(error.message || "Preferences could not be saved.", "alert");
    } finally {
      setSavingPrefs(false);
    }
  }

  async function markRead(id) {
    if (!id || markingId === id) return;
    setMarkingId(id);
    showNotice("");
    try {
      const data = await readJson(
        `/api/notifications/${encodeURIComponent(id)}/read`,
        { method: "POST" },
      );
      inbox.setValue((current) => {
        if (!current) return current;
        const nextNotifications = (current.notifications || []).map((item) =>
          item.id === id ? { ...item, ...data.notification } : item,
        );
        const unread = nextNotifications.filter((item) => !item.is_read).length;
        return { ...current, notifications: nextNotifications, unread };
      });
    } catch (error) {
      showNotice(error.message || "Could not mark that notification as read.", "alert");
    } finally {
      setMarkingId(null);
    }
  }

  async function markAllRead() {
    if (markingAll || unreadCount < 1) return;
    setMarkingAll(true);
    showNotice("");
    try {
      await readJson("/api/notifications/read-all", { method: "POST" });
      await inbox.refresh();
      showNotice("All notifications were marked as read.");
    } catch (error) {
      showNotice(error.message || "Could not mark notifications as read.", "alert");
    } finally {
      setMarkingAll(false);
    }
  }

  function openOrder(orderId) {
    if (!orderId || typeof navigate !== "function") return;
    navigate(`/orders/${encodeURIComponent(orderId)}`);
  }

  return (
    <section className="ops-page notifications-page">
      <header className="page-heading">
        <p className="eyebrow">YOUR ACCOUNT</p>
        <h1>Notifications</h1>
        <p>Order and payment updates, with controls for how you receive them.</p>
      </header>

      <form className="ops-order-card notification-prefs-card" onSubmit={save}>
        <div className="notification-section-head">
          <h2>Preferences</h2>
          <p>
            Critical order and payment alerts stay available in-app even when general
            in-app updates are turned off.
          </p>
        </div>
        {(
          [
            [
              "in_app_enabled",
              "In-app notifications",
              "Show updates in this Notifications centre.",
            ],
            [
              "email_enabled",
              "Email",
              "Requires a verified email. External delivery stays disabled in local test mode.",
            ],
            [
              "sms_enabled",
              "SMS",
              "Requires a verified phone number. External delivery stays disabled in local test mode.",
            ],
          ]
        ).map(([name, label, help]) => (
          <label key={name} className="ops-checkbox" htmlFor={`pref-${name}`}>
            <input
              id={`pref-${name}`}
              type="checkbox"
              name={name}
              checked={Boolean(draftPrefs[name])}
              disabled={preferences.loading || savingPrefs}
              onChange={(event) =>
                setDraftPrefs((current) => ({
                  ...current,
                  [name]: event.target.checked,
                }))
              }
            />
            <span>
              <strong>{label}</strong>
              <small>{help}</small>
            </span>
          </label>
        ))}
        <button
          className="primary-action"
          type="submit"
          disabled={preferences.loading || savingPrefs || !prefsDirty}
        >
          {savingPrefs ? "Saving…" : "Save preferences"}
        </button>
      </form>

      {notice && (
        <p
          className={noticeTone === "alert" ? "page-error" : "notification-notice"}
          role={noticeTone === "alert" ? "alert" : "status"}
        >
          {notice}
        </p>
      )}
      {preferences.error && (
        <p className="page-error" role="alert">
          {preferences.error}
          <button type="button" onClick={() => void preferences.refresh()}>
            Try again
          </button>
        </p>
      )}

      <div className="notification-section-head notification-history-head">
        <div>
          <h2>Notification history</h2>
          <p>
            {unreadCount > 0
              ? `${unreadCount} unread update${unreadCount === 1 ? "" : "s"}`
              : "You are up to date."}
          </p>
        </div>
        {unreadCount > 0 && (
          <button
            className="secondary-action"
            type="button"
            disabled={markingAll}
            onClick={() => void markAllRead()}
          >
            <CheckCheck size={14} />
            {markingAll ? "Marking…" : "Mark all as read"}
          </button>
        )}
      </div>

      {inbox.loading ? (
        <p className="menu-state" role="status">
          Loading notifications…
        </p>
      ) : inbox.error ? (
        <p className="page-error" role="alert">
          {inbox.error}
          <button type="button" onClick={() => void inbox.refresh()}>
            Try again
          </button>
        </p>
      ) : notifications.length === 0 ? (
        <div className="page-empty-state">
          <Bell size={22} />
          <h2>No notifications yet</h2>
          <p>
            Order confirmations, payment updates and delivery progress will appear
            here as your orders move forward.
          </p>
          {typeof navigate === "function" && (
            <button className="text-action" type="button" onClick={() => navigate("/orders")}>
              View my orders
            </button>
          )}
        </div>
      ) : (
        <div className="notifications-list">
          {notifications.map((item) => {
            const unread = !item.is_read;
            return (
              <article
                className={`ops-order-card notification-card${unread ? " is-unread" : " is-read"}`}
                key={item.id}
              >
                <div className="notification-card-top">
                  <p className="eyebrow">
                    {humanizeEventType(item.event_type)}
                    {item.created_at
                      ? ` · ${new Date(item.created_at).toLocaleString()}`
                      : ""}
                  </p>
                  {unread ? (
                    <span className="notification-unread-pill">Unread</span>
                  ) : (
                    <span className="notification-read-pill">Read</span>
                  )}
                </div>
                <h3>{item.title}</h3>
                <p>{item.body}</p>
                <div className="notification-card-actions">
                  {item.order_id && (
                    <button
                      className="secondary-action"
                      type="button"
                      onClick={() => openOrder(item.order_id)}
                    >
                      View order
                    </button>
                  )}
                  {unread && (
                    <button
                      className="text-action"
                      type="button"
                      disabled={markingId === item.id}
                      onClick={() => void markRead(item.id)}
                    >
                      {markingId === item.id ? "Updating…" : "Mark as read"}
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

const SUPPORT_CATEGORIES = [
  {
    value: "order_status",
    label: "Order status",
    hint: "Order not updating, restaurant has not accepted, or the order looks delayed.",
  },
  {
    value: "payment_refund",
    label: "Payment or refund",
    hint: "Amount deducted without confirmation, payment failed, refund missing, or wrong charge.",
  },
  {
    value: "delivery",
    label: "Delivery",
    hint: "Order not delivered, partner cannot find the address, or incorrect delivery status.",
  },
  {
    value: "product_quality",
    label: "Product quality",
    hint: "Missing item, wrong item, damaged packaging, or poor quality food.",
  },
  {
    value: "substitution",
    label: "Substitution",
    hint: "Incorrect grocery replacement, unapproved substitute, or price discrepancy.",
  },
  {
    value: "other",
    label: "Other",
    hint: "General account or service questions that are not tied to a specific issue type.",
  },
];

const SUPPORT_STATUS_LABELS = {
  open: "Submitted",
  in_review: "In progress",
  resolved: "Resolved",
  closed: "Closed",
};

function supportStatusLabel(status) {
  return SUPPORT_STATUS_LABELS[status] || humanizeEventType(status);
}

function supportCategoryLabel(category) {
  return SUPPORT_CATEGORIES.find((item) => item.value === category)?.label || humanizeEventType(category);
}

const EMPTY_SUPPORT_FORM = {
  order_id: "",
  category: "product_quality",
  subject: "",
  description: "",
};

const DESCRIPTION_PREVIEW_CHARS = 280;

/** Collapsed preview for long untrusted text; full text remains in the DOM when expanded. */
export function ExpandableText({ text, className = "", previewChars = DESCRIPTION_PREVIEW_CHARS }) {
  const [expanded, setExpanded] = useState(false);
  const value = String(text || "");
  const needsToggle = value.length > previewChars;
  const shown = !needsToggle || expanded ? value : `${value.slice(0, previewChars).trimEnd()}…`;
  return (
    <div className={`expandable-text ${className}`.trim()}>
      <p className="expandable-text-body">{shown}</p>
      {needsToggle && (
        <button
          className="text-action expandable-text-toggle"
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((current) => !current)}
        >
          {expanded ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}

export function CustomerSupportPage({ navigate }) {
  const loadRequests = useCallback(() => readJson("/api/support"), []);
  const loadOrders = useCallback(() => readJson("/api/orders?limit=20"), []);
  const requests = useLoad(loadRequests, "Support requests are unavailable.");
  const orders = useLoad(loadOrders, "Recent orders are unavailable.");
  const [form, setForm] = useState(EMPTY_SUPPORT_FORM);
  const [fieldErrors, setFieldErrors] = useState({});
  const [notice, setNotice] = useState("");
  const [noticeTone, setNoticeTone] = useState("status");
  const [submitting, setSubmitting] = useState(false);
  const [expandedId, setExpandedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const categoryMeta = useMemo(
    () => SUPPORT_CATEGORIES.find((item) => item.value === form.category) || SUPPORT_CATEGORIES[0],
    [form.category],
  );
  const recentOrders = orders.value?.orders || [];

  function updateField(name, value) {
    setForm((current) => ({ ...current, [name]: value }));
    setFieldErrors((current) => {
      if (!current[name]) return current;
      const next = { ...current };
      delete next[name];
      return next;
    });
  }

  function validateForm() {
    const errors = {};
    const subject = form.subject.trim();
    const description = form.description.trim();
    if (subject.length < 4) errors.subject = "Subject must be at least 4 characters.";
    if (subject.length > 160) errors.subject = "Subject must be 160 characters or fewer.";
    if (description.length < 10) errors.description = "Description must be at least 10 characters.";
    if (description.length > 3000) errors.description = "Description must be 3000 characters or fewer.";
    if (!form.category) errors.category = "Choose an issue category.";
    return errors;
  }

  async function submit(event) {
    event.preventDefault();
    if (submitting) return;
    setNotice("");
    const errors = validateForm();
    setFieldErrors(errors);
    if (Object.keys(errors).length) {
      setNoticeTone("alert");
      setNotice("Please fix the highlighted fields before submitting.");
      return;
    }
    const payload = {
      order_id: form.order_id.trim() || null,
      category: form.category,
      subject: form.subject.trim(),
      description: form.description.trim(),
    };
    setSubmitting(true);
    try {
      const result = await readJson("/api/support", {
        method: "POST",
        headers: { "Idempotency-Key": `support:${crypto.randomUUID()}` },
        body: JSON.stringify(payload),
      });
      setForm(EMPTY_SUPPORT_FORM);
      setFieldErrors({});
      setNoticeTone("status");
      setNotice(
        result.replayed
          ? "This request was already submitted. Showing your existing ticket."
          : "Your support request was submitted. You can track it below.",
      );
      await requests.refresh();
      if (result.request?.id) {
        setExpandedId(result.request.id);
        setDetailLoading(true);
        try {
          const data = await readJson(`/api/support/${encodeURIComponent(result.request.id)}`);
          setDetail(data.request);
        } catch {
          setDetail(result.request);
        } finally {
          setDetailLoading(false);
        }
      }
    } catch (error) {
      setNoticeTone("alert");
      setNotice(error.message || "Your support request could not be submitted.");
    } finally {
      setSubmitting(false);
    }
  }

  async function openDetails(requestId) {
    if (expandedId === requestId) {
      setExpandedId(null);
      setDetail(null);
      return;
    }
    setExpandedId(requestId);
    setDetailLoading(true);
    setDetail(null);
    try {
      const data = await readJson(`/api/support/${encodeURIComponent(requestId)}`);
      setDetail(data.request);
    } catch (error) {
      setNoticeTone("alert");
      setNotice(error.message || "Request details are unavailable.");
      setExpandedId(null);
    } finally {
      setDetailLoading(false);
    }
  }

  return (
    <section className="ops-page support-page">
      <header className="page-heading">
        <p className="eyebrow">CUSTOMER CARE</p>
        <h1>Get support</h1>
        <p>
          Tell us what went wrong with an order or your account. Our team reviews every request and
          updates the status here.
        </p>
      </header>

      <form className="ops-order-card support-form" onSubmit={submit} noValidate>
        <div className="support-form-intro">
          <h2>Submit a support request</h2>
          <p>Order linking is optional. Choose a category that best matches the issue.</p>
        </div>

        <div className="support-form-fields">
          <label className="support-field" htmlFor="support-order-id">
            <span>Order ID (optional)</span>
            <select
              id="support-order-id"
              name="order_id"
              value={form.order_id}
              onChange={(event) => updateField("order_id", event.target.value)}
              disabled={orders.loading}
            >
              <option value="">No linked order</option>
              {recentOrders.map((order) => (
                <option key={order.order_id} value={order.order_id}>
                  {order.order_id.slice(-10)} · {order.restaurant_name || "Order"} ·{" "}
                  {order.status?.replaceAll("_", " ") || "unknown"}
                </option>
              ))}
            </select>
            {orders.error ? (
              <small className="support-field-hint is-error">{orders.error}</small>
            ) : (
              <small className="support-field-hint">
                Only your recent orders appear here. Leave blank for account questions.
              </small>
            )}
          </label>

          <label className="support-field" htmlFor="support-category">
            <span>Issue category</span>
            <select
              id="support-category"
              name="category"
              value={form.category}
              onChange={(event) => updateField("category", event.target.value)}
              required
              aria-invalid={Boolean(fieldErrors.category)}
            >
              {SUPPORT_CATEGORIES.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
            <small className="support-field-hint">{categoryMeta.hint}</small>
            {fieldErrors.category && (
              <small className="support-field-error" role="alert">
                {fieldErrors.category}
              </small>
            )}
          </label>

          <label className="support-field" htmlFor="support-subject">
            <span>Subject</span>
            <input
              id="support-subject"
              name="subject"
              value={form.subject}
              onChange={(event) => updateField("subject", event.target.value)}
              minLength={4}
              maxLength={160}
              required
              aria-invalid={Boolean(fieldErrors.subject)}
              placeholder="Short summary of the issue"
              autoComplete="off"
            />
            <small className="support-field-hint">{form.subject.trim().length}/160</small>
            {fieldErrors.subject && (
              <small className="support-field-error" role="alert">
                {fieldErrors.subject}
              </small>
            )}
          </label>

          <label className="support-field" htmlFor="support-description">
            <span>Description</span>
            <textarea
              id="support-description"
              name="description"
              value={form.description}
              onChange={(event) => updateField("description", event.target.value)}
              minLength={10}
              maxLength={3000}
              required
              rows={6}
              aria-invalid={Boolean(fieldErrors.description)}
              placeholder="Share what happened, what you expected, and any item names or amounts involved."
            />
            <small className="support-field-hint">{form.description.trim().length}/3000</small>
            {fieldErrors.description && (
              <small className="support-field-error" role="alert">
                {fieldErrors.description}
              </small>
            )}
          </label>
        </div>

        <div className="support-form-actions">
          <button className="primary-action" type="submit" disabled={submitting}>
            {submitting ? "Submitting…" : "Submit request"}
          </button>
        </div>
      </form>

      {notice && (
        <p
          className={`support-notice${noticeTone === "alert" ? " is-error" : ""}`}
          role={noticeTone === "alert" ? "alert" : "status"}
        >
          {notice}
        </p>
      )}

      <div className="support-requests-head">
        <div>
          <h2>Your requests</h2>
          <p>Track status updates and support responses for every ticket you submit.</p>
        </div>
        <button
          className="secondary-action"
          type="button"
          onClick={() => void requests.refresh()}
          disabled={requests.loading}
        >
          {requests.loading ? "Refreshing…" : "Refresh"}
        </button>
      </div>

      {requests.loading && !requests.value ? (
        <p role="status">Loading requests…</p>
      ) : requests.error ? (
        <div className="ops-empty" role="alert">
          <p>{requests.error}</p>
          <button className="secondary-action" type="button" onClick={() => void requests.refresh()}>
            Try again
          </button>
        </div>
      ) : !(requests.value?.requests || []).length ? (
        <p className="ops-empty">You have not submitted any support requests yet.</p>
      ) : (
        <div className="support-request-list">
          {(requests.value?.requests || []).map((item) => {
            const open = expandedId === item.id;
            const shown = open && detail?.id === item.id ? detail : item;
            return (
              <article className="ops-order-card support-request-card" key={item.id}>
                <div className="support-request-top">
                  <p className="eyebrow">
                    {supportStatusLabel(shown.status)} · {supportCategoryLabel(shown.category)}
                  </p>
                  <span className={`support-status-pill is-${shown.status}`}>
                    {supportStatusLabel(shown.status)}
                  </span>
                </div>
                <h3 className="support-request-subject">{shown.subject}</h3>
                <p className="support-request-meta">
                  Ref {shown.id.slice(0, 8).toUpperCase()}
                  {shown.created_at ? ` · Submitted ${new Date(shown.created_at).toLocaleString()}` : ""}
                  {shown.updated_at ? ` · Updated ${new Date(shown.updated_at).toLocaleString()}` : ""}
                </p>
                <ExpandableText text={shown.description} className="support-request-body" />
                {shown.order_id && (
                  <p className="support-request-order">
                    Linked order {shown.order_id}
                    {typeof navigate === "function" && (
                      <>
                        {" · "}
                        <button
                          className="text-action"
                          type="button"
                          onClick={() => navigate(`/orders/${encodeURIComponent(shown.order_id)}`)}
                        >
                          View order
                        </button>
                      </>
                    )}
                  </p>
                )}
                {shown.resolution_notes && (
                  <div className="support-resolution">
                    <strong>Support response:</strong>
                    <ExpandableText text={shown.resolution_notes} />
                  </div>
                )}
                <div className="support-request-actions">
                  <button
                    className="secondary-action"
                    type="button"
                    onClick={() => void openDetails(item.id)}
                    aria-expanded={open}
                  >
                    {open ? "Hide history" : "View history"}
                  </button>
                </div>
                {open && (
                  <div className="support-history" aria-live="polite">
                    {detailLoading ? (
                      <p role="status">Loading history…</p>
                    ) : (detail?.history || []).length ? (
                      <ol>
                        {(detail.history || []).map((event, index) => (
                          <li key={`${event.created_at}-${index}`}>
                            <strong>
                              {event.status_label || supportStatusLabel(event.to_status) || humanizeEventType(event.action)}
                            </strong>
                            {event.note ? <span> — {event.note}</span> : null}
                            {event.created_at ? (
                              <time dateTime={event.created_at}>
                                {new Date(event.created_at).toLocaleString()}
                              </time>
                            ) : null}
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <p>No status history is available yet.</p>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
