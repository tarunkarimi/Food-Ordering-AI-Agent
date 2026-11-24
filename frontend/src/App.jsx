import { useEffect, useMemo, useState } from "react";
import { ArrowRight } from "lucide-react";
import "./App.css";
import { GlobalFooter, GlobalNavigation } from "./components/GlobalNavigation";
import { getMenuItemCategory } from "./utils/menu";
import { apiRequest } from "./auth/auth";
import { useBrowserRouter } from "./routing/useBrowserRouter";
import {
  AppLoadingState,
  AssistantPage,
  CartPage,
  CheckoutPage,
  DishDetailsPage,
  HomePage,
  MenuPage,
  OrderConfirmationPage,
  OrdersPage,
  ProfilePage,
} from "./pages/CustomerPages";

const MENU_API = import.meta.env.VITE_MENU_API_URL || "/menu-api";
const AI_API = import.meta.env.VITE_AI_API_URL || "";
const RESTAURANT_SUBDOMAIN =
  import.meta.env.VITE_RESTAURANT_SUBDOMAIN || "test";

const FRONTEND_REQUEST_TIMEOUT_MS = 15000;

async function fetchWithTimeout(
  url,
  options = {},
  timeoutMs = FRONTEND_REQUEST_TIMEOUT_MS
) {
  const controller = new AbortController();
  const timeoutId = setTimeout(
    () => controller.abort(),
    timeoutMs
  );

  try {
    return await fetch(url, {
      ...options,
      signal: controller.signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") {
      throw new Error("The request timed out. Please try again.");
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

function normalizeAssistantContent(content) {
  if (!content) return "";

  let value = String(content).trim();
  if (!value) return "";

  // Extract the human-readable text from the older structured response.
  const textMatch = value.match(
    /['"]text['"]\s*:\s*(["'])([\s\S]*?)\1\s*,\s*['"]extras['"]\s*:/
  );

  if (textMatch && textMatch[2]) {
    return decodeEscapedText(textMatch[2]).trim();
  }

  // Convert raw menu-item/tool objects into readable assistant text.
  const titleMatches = [
    ...value.matchAll(
      /(?:['"]?title['"]?\s*[:=]\s*['"]?)([^,'"}\]\r\n]+?)(?:['"]?\s*(?:,|}|]|$))/gi
    ),
  ]
    .map((match) => match[1].trim())
    .filter(Boolean);

  const uniqueTitles = [...new Set(titleMatches)];

  if (uniqueTitles.length > 0) {
    if (uniqueTitles.length === 1) {
      const priceMatch = value.match(
        /(?:['"]?(?:base_price|price)['"]?\s*[:=]\s*['"]?)(\d+(?:\.\d+)?)/i
      );

      if (priceMatch) {
        return `I recommend ${uniqueTitles[0]} (₹${Number(priceMatch[1]).toFixed(2)}).`;
      }

      return `I recommend ${uniqueTitles[0]}.`;
    }

    return `Here are some options I recommend: ${uniqueTitles.join(", ")}.`;
  }

  // JSON arrays/objects without a directly matched title.
  try {
    const parsed = JSON.parse(value);

    const items = Array.isArray(parsed)
      ? parsed
      : Array.isArray(parsed?.items)
        ? parsed.items
        : [parsed];

    const titles = items
      .map((item) => item?.title)
      .filter((title) => typeof title === "string" && title.trim());

    if (titles.length) {
      const unique = [...new Set(titles.map((title) => title.trim()))];

      return unique.length === 1
        ? `I recommend ${unique[0]}.`
        : `Here are some options I recommend: ${unique.join(", ")}.`;
    }
  } catch {
    // Not JSON; continue with normal text.
  }

  // Never expose raw structured-looking objects to the user.
  if (
    (value.startsWith("{") || value.startsWith("[")) &&
    /(?:id|title|variations|item_id)\s*[:=]/i.test(value)
  ) {
    return "I found a menu recommendation, but I couldn't format its details. Please try asking for a recommendation again.";
  }

  return value;
}


function decodeEscapedText(text) {
  if (!text) return "";

  try {
    return JSON.parse(
      `"${text.replace(/"/g, '\\"')}"`
    );
  } catch {
    return text
      .replace(/\\n/g, "\n")
      .replace(/\\"/g, '"')
      .replace(/\\'/g, "'")
      .replace(/\\\\/g, "\\");
  }
}

const NO_VARIATION_ID = "no_variant";

function resolveRoute(path) {
  const normalized = path.replace(/\/+$/, "") || "/";
  const itemMatch = normalized.match(/^\/menu\/([^/]+)$/);
  if (itemMatch) {
    try { return { page: "dish", itemId: decodeURIComponent(itemMatch[1]) }; }
    catch { return { page: "not-found" }; }
  }
  const orderMatch = normalized.match(/^\/orders\/([^/]+)$/);
  if (orderMatch) {
    try { return { page: "order-detail", orderId: decodeURIComponent(orderMatch[1]) }; }
    catch { return { page: "not-found" }; }
  }
  if (["/", "/menu", "/cart", "/checkout", "/orders", "/assistant", "/profile"].includes(normalized)) {
    return { page: normalized === "/" ? "home" : normalized.slice(1) };
  }
  return { page: "not-found" };
}

function canonicalVariationId(item, itemId) {
  const variation = item?.variation;
  const objectVariationId =
    variation && typeof variation === "object"
      ? variation.id
      : undefined;
  const explicitId =
    objectVariationId !== undefined &&
    objectVariationId !== null &&
    String(objectVariationId).trim()
      ? objectVariationId
      : item?.variation_id;

  if (typeof explicitId === "string" && explicitId.trim()) {
    return explicitId.trim();
  }
  if (typeof explicitId === "number" && Number.isFinite(explicitId)) {
    return String(explicitId);
  }

  const normalizedItemId = String(
    itemId ?? item?.item_id ?? item?.id ?? "",
  );
  const itemKey = item?.key ?? item?.id;
  const keyPrefix = normalizedItemId ? `${normalizedItemId}|` : "";

  if (
    keyPrefix &&
    typeof itemKey === "string" &&
    itemKey.startsWith(keyPrefix)
  ) {
    const keyVariationId = itemKey.slice(keyPrefix.length).trim();
    if (keyVariationId) return keyVariationId;
  }

  if (typeof variation === "string" && variation.trim()) {
    return variation.trim();
  }

  return NO_VARIATION_ID;
}

function App({ authenticatedUser, onSignOut }) {
  const { path, navigate } = useBrowserRouter();
  const route = resolveRoute(path);
  const [menu, setMenu] = useState([]);
  const [restaurant, setRestaurant] =
    useState("Test Restaurant");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedCategory, setSelectedCategory] = useState("All");
  const [sortOrder, setSortOrder] = useState("recommended");
  const [loadingMenu, setLoadingMenu] =
    useState(true);
  const [menuError, setMenuError] = useState("");

  const [cart, setCart] = useState([]);
  const [selectedVariation, setSelectedVariation] = useState(null);
  const [selectedVariationItemId, setSelectedVariationItemId] = useState(null);
  const [variationQuantity, setVariationQuantity] = useState(1);

  const [messages, setMessages] = useState([
    {
      role: "assistant",
      content:
        "Namaste! 🙏 I'm your AI food assistant. Ask me about the menu or tell me what you'd like to order.",
    },
  ]);

  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [cartUpdating, setCartUpdating] =
    useState(false);

  const [order, setOrder] = useState(null);
  const [detailOrderResult, setDetailOrderResult] = useState(null);
  const [cancellingOrderId, setCancellingOrderId] = useState(null);
  const [orderActionError, setOrderActionError] = useState("");
  const [placingOrder, setPlacingOrder] =
    useState(false);
  const [checkoutError, setCheckoutError] = useState("");

  const [sessionId] = useState(() => {
    const existingSession =
      localStorage.getItem(
        "food_agent_session"
      );

    if (existingSession) {
      return existingSession;
    }

    const newSession = crypto.randomUUID();

    localStorage.setItem(
      "food_agent_session",
      newSession
    );

    return newSession;
  });

  const checkoutIntentStorageKey = `food_agent_checkout_intent:${sessionId}`;

  const cartItemCount = useMemo(
    () =>
      cart.reduce(
        (total, item) =>
          total + Number(item.quantity || 0),
        0
      ),
    [cart]
  );

  const subtotal = useMemo(
    () =>
      cart.reduce(
        (total, item) =>
          total +
          Number(item.base_price || 0) *
            Number(item.quantity || 0),
        0
      ),
    [cart]
  );

  const categories = useMemo(() => {
    const values = menu
      .map(getMenuItemCategory)
      .filter(Boolean);
    return ["All", ...new Set(values)];
  }, [menu]);

  const visibleMenu = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return menu.filter((item) => {
      const category = getMenuItemCategory(item);
      const matchesCategory =
        selectedCategory === "All" || category === selectedCategory;
      const matchesSearch =
        !query ||
        [item.title, item.description, category, ...(Array.isArray(item.tags) ? item.tags : []), ...(Array.isArray(item.labels) ? item.labels : [])]
          .filter(Boolean)
          .some((value) => String(value).toLowerCase().includes(query));
      return matchesCategory && matchesSearch;
    });
  }, [menu, searchQuery, selectedCategory]);

  const sortedMenu = useMemo(() => {
    const items = [...visibleMenu];
    if (sortOrder === "name") return items.sort((a, b) => String(a.title).localeCompare(String(b.title)));
    if (sortOrder === "price-low") return items.sort((a, b) => getItemPrice(a) - getItemPrice(b));
    if (sortOrder === "price-high") return items.sort((a, b) => getItemPrice(b) - getItemPrice(a));
    return items;
  }, [visibleMenu, sortOrder]);

  useEffect(() => {
    async function initializeApp() {
      const loadedRestaurant = await loadMenu();
      if (loadedRestaurant) {
        await syncCartFromAI(sessionId, loadedRestaurant);
      } else {
        setCart([]);
      }
    }

    void initializeApp();
  }, [sessionId]);

  const activeDish = route.page === "dish"
    ? menu.find((item) => String(item.id) === String(route.itemId)) || null
    : null;
  const activeDishVariations = Array.isArray(activeDish?.variations) ? activeDish.variations : [];
  const activeDishVariation = String(selectedVariationItemId) === String(route.itemId)
    ? selectedVariation
    : activeDishVariations[0] || null;

  useEffect(() => {
    if (route.page !== "order-detail") return undefined;
    if (order?.order_id === route.orderId) return undefined;

    let active = true;
    apiRequest(`/api/orders/${encodeURIComponent(route.orderId)}`)
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error("We couldn’t find this order.");
        if (active) setDetailOrderResult({ orderId: route.orderId, order: data, error: "" });
      })
      .catch((error) => { if (active) setDetailOrderResult({ orderId: route.orderId, order: null, error: error.message || "Order details are unavailable." }); });
    return () => { active = false; };
  }, [route.page, route.orderId, order?.order_id]);

  const detailOrder = order?.order_id === route.orderId
    ? order
    : detailOrderResult && detailOrderResult.orderId === route.orderId ? detailOrderResult.order : null;
  const detailOrderError = detailOrderResult && detailOrderResult.orderId === route.orderId ? detailOrderResult.error : "";
  const detailOrderLoading = route.page === "order-detail" && !detailOrder && !detailOrderError;

  async function loadMenu() {
    try {
      setLoadingMenu(true);
      setMenuError("");

      const response = await fetchWithTimeout(
        `${MENU_API}/?subdomain=${encodeURIComponent(RESTAURANT_SUBDOMAIN)}`
      );

      if (!response.ok) {
        throw new Error("Menu request failed.");
      }

      const data = await response.json();
      const validEnvelope =
        data &&
        typeof data === "object" &&
        data.subdomain === RESTAURANT_SUBDOMAIN &&
        typeof data.restaurant_name === "string" &&
        data.restaurant_name.trim() &&
        Array.isArray(data.items) &&
        data.items.every(
          (item) =>
            item &&
            typeof item === "object" &&
            (typeof item.id === "string" || typeof item.id === "number") &&
            typeof item.title === "string" &&
            item.title.trim()
        );

      if (!validEnvelope) {
        throw new Error("Menu identity or contents could not be verified.");
      }

      setMenu(data.items);
      setRestaurant(data.restaurant_name.trim());

      if (!data.items.length) {
        setMenuError("The restaurant returned an empty menu.");
      }

      return data.restaurant_name.trim();
    } catch {
      console.warn("Restaurant menu verification failed.");
      setMenu([]);
      setMenuError("Could not verify the restaurant menu. Please try again later.");
      return null;
    } finally {
      setLoadingMenu(false);
    }
  }

  async function syncCartFromAI(
    currentSessionId,
    currentRestaurant = restaurant
  ) {
    try {
      const response = await fetchWithTimeout(
        `${AI_API}/api/chats/state?session_id=${encodeURIComponent(
          currentSessionId
        )}&restaurant_name=${encodeURIComponent(
          currentRestaurant || "Test Restaurant"
        )}&subdomain=${encodeURIComponent(RESTAURANT_SUBDOMAIN)}`
      );

      if (!response.ok) {
        throw new Error(
          `State request failed: ${response.status}`
        );
      }

      const data = await response.json();

      const backendCart = data?.cart ?? data?.[0]?.cart;

      if (
        !backendCart ||
        !Array.isArray(backendCart.items)
      ) {
        setCart([]);
        return;
      }

      const syncedCart =
        backendCart.items.flatMap(
          (item) =>
            (item.units || []).map((unit) => {
              const variationId = canonicalVariationId(
                { key: unit.key, variation: unit.variation },
                item.item_id,
              );
              const variation =
                variationId === NO_VARIATION_ID
                  ? null
                  : unit.variation && typeof unit.variation === "object"
                    ? { ...unit.variation, id: variationId }
                    : {
                        id: variationId,
                        name:
                          typeof unit.variation === "string"
                            ? unit.variation
                            : variationId,
                      };

              return {
                id: unit.key || `${item.item_id}|${variationId}`,
                item_id: item.item_id,
                title: item.title,
                quantity: Number(
                  unit.quantity || 0
                ),
                base_price: Number(
                  unit.base_price || 0
                ),
                variation,
              };
            })
        );

      setCart(
        syncedCart.filter(
          (item) =>
            item.quantity > 0
        )
      );
    } catch {
      console.warn("Cart state could not be refreshed.");
    }
  }

  async function manualCartRequest(
    endpoint,
    item,
    quantity = 1
  ) {
    try {
      setCartUpdating(true);

      const response = await fetchWithTimeout(
        `${AI_API}/api/chats/cart/${endpoint}`,
        {
          method: "POST",
          headers: {
            "Content-Type":
              "application/json",
          },
          body: JSON.stringify({
            session_id: sessionId,
            restaurant_name:
              restaurant,
            subdomain: RESTAURANT_SUBDOMAIN,
            item_id:
              item?.item_id ||
              item?.id ||
              null,
            title:
              item?.title || null,
            quantity,
            variation_id:
              canonicalVariationId(item, item?.item_id || item?.id),
          }),
        }
      );

      if (!response.ok) {
        throw new Error("I couldn't update your cart. Please try again.");
      }

      await syncCartFromAI(sessionId);
      return true;
    } catch (error) {
      console.warn("Cart update request failed.");

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: error.message,
        },
      ]);
      return false;
    } finally {
      setCartUpdating(false);
    }
  }

  function getItemVariations(item) {
    return Array.isArray(item?.variations)
      ? item.variations
      : [];
  }

  function getItemPrice(item) {
    if (item?.variation?.price !== undefined) {
      return Number(item.variation.price || 0);
    }

    return Number(item?.base_price || 0);
  }

  function openItemDetails(item) {
    const variations = getItemVariations(item);
    setSelectedVariation(variations[0] || null);
    setSelectedVariationItemId(item.id);
    setVariationQuantity(1);
    navigate(`/menu/${encodeURIComponent(item.id)}`);
  }

  function handleMenuAdd(item) {
    if (getItemVariations(item).length) {
      openItemDetails(item);
      return;
    }
    return addToCart(item);
  }

  async function addFromDetails(item, quantity) {
    const itemVariation = String(selectedVariationItemId) === String(item.id)
      ? selectedVariation
      : getItemVariations(item)[0] || null;
    const selectedItem = itemVariation
      ? { ...item, variation: itemVariation }
      : item;
    const added = await addToCart(selectedItem, quantity);
    if (added) navigate("/cart");
  }

  async function addToCart(item, quantity = 1) {
    return manualCartRequest(
      "add",
      item,
      quantity
    );
  }

  async function decreaseQuantity(item) {
    await manualCartRequest(
      "remove",
      item,
      1
    );
  }

  async function removeFromCart(item) {
    return manualCartRequest(
      "remove",
      item,
      Number(item.quantity || 1)
    );
  }

  async function clearCart() {
    try {
      setCartUpdating(true);

      const response = await fetchWithTimeout(
        `${AI_API}/api/chats/cart/clear`,
        {
          method: "POST",
          headers: {
            "Content-Type":
              "application/json",
          },
          body: JSON.stringify({
            session_id: sessionId,
            restaurant_name:
              restaurant,
            subdomain: RESTAURANT_SUBDOMAIN,
          }),
        }
      );

      if (!response.ok) {
        throw new Error("I couldn't clear your cart. Please try again.");
      }

      await syncCartFromAI(sessionId);
    } catch (error) {
      console.warn("Clear cart request failed.");

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: error.message,
        },
      ]);
    } finally {
      setCartUpdating(false);
    }
  }

  async function sendMessage(event, directMessage = null) {
    if (event) {
      event.preventDefault();
    }

    const message = (
      directMessage !== null ? directMessage : input
    ).trim();

    if (!message || sending) return;

    setInput("");

    setMessages((previous) => [
      ...previous,
      {
        role: "user",
        content: message,
      },
    ]);

    try {
      setSending(true);

      const response = await fetchWithTimeout(
        `${AI_API}/api/chats/orders`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            session_id: sessionId,
            restaurant_name: restaurant,
            subdomain: RESTAURANT_SUBDOMAIN,
            user_message: message,
          }),
        },
        90000
      );

      if (!response.ok) {
        throw new Error(
          "The AI service is temporarily unavailable. Please try again."
        );
      }

      if (!response.body) {
        throw new Error("AI response stream is unavailable.");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let assistantText = "";
      let streamError = "";

      const processEvent = (eventText) => {
        for (const line of eventText.split(/\r?\n/)) {
          if (!line.startsWith("data:")) continue;

          const payload = line
            .replace(/^data:\s*/, "")
            .trim();

          if (!payload || payload === "[DONE]") continue;

          try {
            const data = JSON.parse(payload);

            if (data?.type === "error") {
              streamError =
                typeof data.content === "string"
                  ? data.content
                  : "The AI service encountered an unexpected error.";
              continue;
            }

            if (
              (
                data?.type === "AIMessage" ||
                data?.type === "assistant"
              ) &&
              typeof data?.content === "string"
            ) {
              assistantText += data.content;
              continue;
            }

            if (
              typeof data?.content === "string" &&
              data?.type !== "tool"
            ) {
              assistantText += data.content;
              continue;
            }

            if (typeof data?.text === "string") {
              assistantText += data.text;
              continue;
            }

            if (typeof data?.message === "string") {
              assistantText += data.message;
            }
          } catch {
            // Ignore malformed SSE lines.
          }
        }
      };

      while (true) {
        const { value, done } = await reader.read();

        if (done) break;

        buffer += decoder.decode(value, {
          stream: true,
        });

        const events = buffer.split(/\r?\n\r?\n/);
        buffer = events.pop() || "";

        for (const eventText of events) {
          processEvent(eventText);
        }
      }

      buffer += decoder.decode();

      if (buffer.trim()) {
        processEvent(buffer);
      }

      if (streamError) {
        throw new Error(streamError);
      }

      assistantText = normalizeAssistantContent(assistantText);

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content:
            assistantText ||
            "I received your request, but I couldn't format the AI response.",
        },
      ]);

      void syncCartFromAI(sessionId);
    } catch (error) {
      console.warn("AI request failed.");

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content:
            (error?.message === "The request timed out. Please try again."
              ? error.message
              : null) ||
            "The AI service encountered an unexpected error. Please try again.",
        },
      ]);
    } finally {
      setSending(false);
    }
  }


  async function placeOrder() {
    if (
      cart.length === 0 ||
      placingOrder
    ) {
      return;
    }

    try {
      setPlacingOrder(true);
      setCheckoutError("");

      const cartFingerprint = JSON.stringify(
        {
          restaurant,
          subdomain: RESTAURANT_SUBDOMAIN,
          items: cart
          .map((item) => ({
            itemKey: item.item_key || item.key,
            itemId: item.item_id || item.itemId,
            quantity: Number(item.quantity || 0),
            variationId: item.variation_id || item.variationId || null,
          }))
          .sort((left, right) => String(left.itemKey).localeCompare(String(right.itemKey))),
        }
      );
      let checkoutIntent = null;
      try {
        checkoutIntent = JSON.parse(
          sessionStorage.getItem(checkoutIntentStorageKey) || "null"
        );
      } catch {
        checkoutIntent = null;
      }
      if (
        !checkoutIntent ||
        checkoutIntent.cartFingerprint !== cartFingerprint ||
        typeof checkoutIntent.idempotencyKey !== "string"
      ) {
        checkoutIntent = {
          cartFingerprint,
          idempotencyKey: crypto.randomUUID(),
        };
        sessionStorage.setItem(
          checkoutIntentStorageKey,
          JSON.stringify(checkoutIntent)
        );
      }

      const response = await fetchWithTimeout(
        "/api/cart/checkout",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Idempotency-Key": checkoutIntent.idempotencyKey,
          },
          body: JSON.stringify({
            confirm: true,
          }),
        }
      );

      const data =
        await response.json();

      if (!response.ok) {
        if (response.headers.get("X-Checkout-Intent-Completed") === "true") {
          sessionStorage.removeItem(checkoutIntentStorageKey);
        }
        throw new Error("I couldn't place the order. Please try again.");
      }

      if (
        !data ||
        typeof data !== "object" ||
        data.success !== true ||
        typeof data.order_id !== "string" ||
        !data.order_id.trim() ||
        data.status !== "confirmed" ||
        typeof data.subtotal !== "number" ||
        !Number.isFinite(data.subtotal) ||
        data.subtotal < 0
      ) {
        throw new Error(
          "The ordering service did not confirm this order. Your cart is still saved; please retry safely."
        );
      }

      sessionStorage.removeItem(checkoutIntentStorageKey);

      const confirmedOrder = {
        ...data,
        order_id: data.order_id.trim(),
      };
      setOrder(confirmedOrder);

      // The persistent checkout clears the server cart;
      // refresh the UI from that source of truth.
      await syncCartFromAI(sessionId);

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: `Your order ${confirmedOrder.order_id} has been confirmed! \u{1F389} Your subtotal is \u20B9${confirmedOrder.subtotal.toFixed(2)}.`,
        },
      ]);
      navigate(`/orders/${encodeURIComponent(confirmedOrder.order_id)}`);
    } catch (error) {
      console.warn("Checkout request failed.");
      setCheckoutError(error.message || "I couldn't place the order. Please try again.");

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: error.message,
        },
      ]);
    } finally {
      setPlacingOrder(false);
    }
  }

  async function cancelOrder(targetOrder = order) {
    if (!targetOrder || cancellingOrderId === targetOrder.order_id) {
      return;
    }

    try {
      setOrderActionError("");
      setCancellingOrderId(targetOrder.order_id);

      const response = await fetchWithTimeout(
        `/api/cart/orders/${encodeURIComponent(targetOrder.order_id)}`,
        {
          method: "DELETE",
        }
      );

      const data =
        await response.json();

      if (!response.ok) {
        throw new Error("I couldn't cancel the order. Please try again.");
      }

      if (
        !data ||
        data.success !== true ||
        data.order_id !== targetOrder.order_id ||
        data.status !== "cancelled"
      ) {
        throw new Error(
          "The ordering service did not confirm cancellation. Your order status is unchanged."
        );
      }

      const cancelledOrder = { ...targetOrder, status: data.status };
      setOrder((previous) => previous?.order_id === targetOrder.order_id ? cancelledOrder : previous);
      setDetailOrderResult({ orderId: targetOrder.order_id, order: cancelledOrder, error: "" });

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: `Your order ${data.order_id} has been cancelled successfully.`,
        },
      ]);
      return true;
    } catch (error) {
      console.warn("Order cancellation request failed.");
      setOrderActionError(error.message || "I couldn't cancel the order. Please try again.");

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: error.message,
        },
      ]);
      return false;
    } finally {
      setCancellingOrderId(null);
    }
  }

  let pageContent;
  switch (route.page) {
    case "home":
      pageContent = <HomePage restaurant={restaurant} menu={menu} loading={loadingMenu} error={menuError} searchQuery={searchQuery} setSearchQuery={setSearchQuery} categories={categories} selectedCategory={selectedCategory} onCategory={setSelectedCategory} navigate={navigate} onDetails={openItemDetails} onAdd={handleMenuAdd} />;
      break;
    case "menu":
      pageContent = <MenuPage restaurant={restaurant} items={sortedMenu} loading={loadingMenu} error={menuError} searchQuery={searchQuery} setSearchQuery={setSearchQuery} categories={categories} selectedCategory={selectedCategory} onCategory={setSelectedCategory} onDetails={openItemDetails} onAdd={handleMenuAdd} onRetry={loadMenu} sortOrder={sortOrder} setSortOrder={setSortOrder} />;
      break;
    case "dish":
      pageContent = loadingMenu ? <AppLoadingState text="Loading dish details..." /> : <DishDetailsPage item={activeDish} selectedVariation={activeDishVariation} setSelectedVariation={(variation) => { setSelectedVariation(variation); setSelectedVariationItemId(activeDish?.id); }} quantity={variationQuantity} setQuantity={setVariationQuantity} onAdd={addFromDetails} navigate={navigate} />;
      break;
    case "cart":
      pageContent = <CartPage cart={cart} cartCount={cartItemCount} menu={menu} subtotal={subtotal} updating={cartUpdating} onAdd={addToCart} onDecrease={decreaseQuantity} onRemove={removeFromCart} onClear={clearCart} navigate={navigate} />;
      break;
    case "checkout":
      pageContent = <CheckoutPage cart={cart} subtotal={subtotal} placing={placingOrder} error={checkoutError} onPlaceOrder={placeOrder} navigate={navigate} />;
      break;
    case "orders":
      pageContent = <OrdersPage navigate={navigate} onReorder={(orderId) => { void sendMessage(null, `Reorder order ${orderId}`); navigate("/assistant"); }} onCancel={cancelOrder} cancellingId={cancellingOrderId} actionError={orderActionError} />;
      break;
    case "order-detail":
      pageContent = <OrderConfirmationPage order={detailOrder} loading={detailOrderLoading} error={detailOrderError} navigate={navigate} onCancel={cancelOrder} cancelling={cancellingOrderId === route.orderId} actionError={orderActionError} />;
      break;
    case "assistant":
      pageContent = <AssistantPage restaurant={restaurant} messages={messages} input={input} setInput={setInput} sending={sending} onSend={sendMessage} />;
      break;
    case "profile":
      pageContent = <ProfilePage user={authenticatedUser} onSignOut={onSignOut} />;
      break;
    default:
      pageContent = <section className="not-found-page"><h1>We couldn’t find that page.</h1><p>Choose a destination to keep exploring FoodAI.</p><button type="button" className="primary-action" onClick={() => navigate("/")}>Go home <ArrowRight size={15} /></button></section>;
  }

  return (
    <div className="app" id="top">
      <GlobalNavigation path={path} navigate={navigate} restaurant={restaurant} cartCount={cartItemCount} user={authenticatedUser} onSignOut={onSignOut} />
      <main className="page-shell routed-page-shell"><div className="routed-page-content" key={path}>{pageContent}</div></main>
      <GlobalFooter navigate={navigate} />
    </div>
  );
}

export default App;
