import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight } from "lucide-react";
import "./App.css";
import { GlobalFooter, GlobalNavigation } from "./components/GlobalNavigation";
import { getMenuItemCategory } from "./utils/menu";
import { apiRequest } from "./auth/auth";
import { clearCheckoutState, reconcileCheckoutState } from "./utils/checkoutState";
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
  RestaurantDetailsPage,
  RestaurantsPage,
  SavedRestaurantsPage,
} from "./pages/CustomerPages";
import {
  CampaignAdminPage,
  AdministratorOperationsPage,
  DeliveryZoneAdminPage,
  FinancialAdminPage,
  PartnerFinancialsPage,
  DeliveryOperationsPage,
  RestaurantOperationsPage,
} from "./pages/OperationsPages";
import { RestaurantManagementPage } from "./pages/RestaurantManagementPages";
import { CustomerNotificationsPage, CustomerSupportPage } from "./pages/CustomerOperationsPages";

const MENU_API = import.meta.env.VITE_MENU_API_URL || "/menu-api";
// Local development routes backend calls through the Vite proxy so the
// configured service port cannot be bypassed by a stale .env.local value.
const AI_API = import.meta.env.DEV ? "" : (import.meta.env.VITE_AI_API_URL || "");
const RESTAURANT_SUBDOMAIN =
  import.meta.env.VITE_RESTAURANT_SUBDOMAIN || "test";
const SELECTED_RESTAURANT_STORAGE_KEY = "food_agent_restaurant_subdomain";

function getSavedRestaurantSubdomain() {
  try {
    const saved = localStorage.getItem(SELECTED_RESTAURANT_STORAGE_KEY)?.trim();
    return saved || RESTAURANT_SUBDOMAIN;
  } catch {
    return RESTAURANT_SUBDOMAIN;
  }
}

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

function buildAssistantGreeting(restaurantName, restaurantMetadata = null, { switched = false } = {}) {
  const name = String(restaurantName || "your selected restaurant").trim() || "your selected restaurant";
  const itemCount = Number(restaurantMetadata?.item_count);
  const isDemo = restaurantMetadata?.listing_type === "demo";
  const catalogEmpty = Number.isFinite(itemCount)
    ? itemCount === 0
    : Array.isArray(restaurantMetadata?.items) && restaurantMetadata.items.length === 0;
  const switchPrefix = switched
    ? `You're now chatting about ${name}. Previous restaurant chat turns were cleared so recommendations stay on this menu only.\n\n`
    : "";
  if (catalogEmpty && isDemo) {
    return (
      `${switchPrefix}Namaste! I'm your FoodAI assistant for ${name}. ` +
      "This listing does not yet have a verified orderable menu, so I cannot invent dishes or prices. " +
      "Ask me about FoodAI ordering help, or pick another restaurant from the Restaurants tab."
    );
  }
  if (catalogEmpty) {
    return (
      `${switchPrefix}Namaste! I'm your FoodAI assistant for ${name}. ` +
      "The current catalog has no dishes yet, so I cannot recommend items until a menu is available."
    );
  }
  return (
    `${switchPrefix}Namaste! I'm your FoodAI assistant for ${name}. ` +
    "Ask about dishes, ingredients, dietary options, or prices from this restaurant's live menu. " +
    "I only recommend items that exist on the current catalog."
  );
}

const NO_VARIATION_ID = "no_variant";
const MAX_CART_LINE_QUANTITY = 99;

function normalizeCartLines(backendCart, restaurantSubdomain) {
  if (!backendCart || !Array.isArray(backendCart.items)) return null;
  const lines = [];

  for (const item of backendCart.items) {
    const units = Array.isArray(item.units) ? item.units : [item];
    for (const unit of units) {
      const itemId = item.item_id ?? unit.item_id;
      const quantity = Number(unit.quantity);
      const price = Number(unit.base_price ?? unit.unit_price);
      if (
        itemId === undefined ||
        !Number.isSafeInteger(quantity) || quantity <= 0 ||
        !Number.isFinite(price) || price < 0
      ) return null;

      const variationId = canonicalVariationId(
        { key: unit.key ?? unit.item_key, variation: unit.variation, variation_id: unit.variation_id },
        itemId,
      );
      const variation = variationId === NO_VARIATION_ID
        ? null
        : unit.variation && typeof unit.variation === "object"
          ? { ...unit.variation, id: variationId }
          : { id: variationId, name: typeof unit.variation === "string" ? unit.variation : variationId };

      lines.push({
        id: unit.key ?? unit.item_key ?? `${itemId}|${variationId}`,
        item_id: itemId,
        title: item.title ?? unit.title ?? "Menu item",
        restaurant_subdomain: restaurantSubdomain,
        quantity,
        base_price: price,
        variation,
      });
    }
  }
  return lines;
}

function friendlyCartError(status, detail, operation = "update") {
  const normalized = typeof detail === "string" ? detail.toLowerCase() : "";
  if (status === 401 || status === 403) return "Your session expired. Sign in again to continue.";
  if (normalized.includes("no longer") || normalized.includes("not currently available")) {
    return "That dish is no longer available. Review the menu and update your cart.";
  }
  if (normalized.includes("price") && normalized.includes("changed")) {
    return "A menu price changed. Review the current menu price before placing your order.";
  }
  if (normalized.includes("variation") && normalized.includes("available")) {
    return "That option is no longer available. Choose another option from the menu.";
  }
  if (normalized.includes("quantity") || normalized.includes("units")) {
    return `Each menu item is limited to ${MAX_CART_LINE_QUANTITY} units per cart line.`;
  }
  if (normalized.includes("empty cart") || normalized.includes("empty cart")) {
    return "Your cart is empty. Add a dish before checkout.";
  }
  if (status === 502 || status === 503 || status === 504) {
    return operation === "checkout"
      ? "The restaurant could not confirm your order yet. Your cart is saved; retry checkout safely."
      : "The restaurant service is temporarily unavailable. Your cart is unchanged; please try again.";
  }
  if (status === 409) return "Your cart or menu changed. Review your cart and try again.";
  return operation === "checkout"
    ? "We couldn't confirm checkout. Your cart is saved; please try again."
    : "We couldn't update your cart. Your saved items are unchanged; please try again.";
}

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
  if (normalized === "/ops/restaurant") return { page: "restaurant-operations" };
  if (normalized === "/ops/restaurant/financials") return { page: "partner-financials" };
  if (normalized === "/ops/delivery") return { page: "delivery-operations" };
  if (normalized === "/ops/delivery/financials") return { page: "partner-financials" };
  if (normalized === "/ops/admin") return { page: "admin-operations" };
  if (normalized === "/ops/admin/campaigns") return { page: "campaign-admin" };
  if (normalized === "/ops/admin/financials") return { page: "financial-admin" };
  if (normalized === "/ops/admin/delivery-zones") return { page: "delivery-zone-admin" };
  if (normalized === "/partner") return { page: "restaurant-management" };
  if (normalized === "/restaurants") return { page: "restaurants" };
  if (normalized === "/favorites") return { page: "favorites" };
  if (normalized === "/notifications") return { page: "notifications" };
  if (normalized === "/support") return { page: "support" };
  const restaurantMatch = normalized.match(/^\/restaurants\/([^/]+)$/);
  if (restaurantMatch) {
    try { return { page: "restaurant-detail", subdomain: decodeURIComponent(restaurantMatch[1]) }; }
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
  const [restaurantMetadata, setRestaurantMetadata] = useState(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedCategory, setSelectedCategory] = useState("All");
  const [sortOrder, setSortOrder] = useState("recommended");
  const [loadingMenu, setLoadingMenu] =
    useState(true);
  const [menuError, setMenuError] = useState("");
  const [restaurants, setRestaurants] = useState([]);
  const [restaurantsReloadKey, setRestaurantsReloadKey] = useState(0);
  const [restaurantsResolvedKey, setRestaurantsResolvedKey] = useState("");
  const [restaurantsErrorState, setRestaurantsErrorState] = useState({ key: "", message: "" });
  const [restaurantsTotal, setRestaurantsTotal] = useState(0);
  const [restaurantFacets, setRestaurantFacets] = useState({ cities: [], cuisines: [], localities: [] });
  const [topRatedRestaurants, setTopRatedRestaurants] = useState([]);
  const [homeGroceryListings, setHomeGroceryListings] = useState([]);
  const [homeGroceryProducts, setHomeGroceryProducts] = useState([]);
  const [restaurantRequest, setRestaurantRequest] = useState({
    q: "", city: "", cuisine: "", locality: "", delivery: "all", diet: "all",
    menu_price: "all", min_rating: "", sort: "name", offset: 0,
  });
  const updateRestaurantRequest = useCallback((params) => setRestaurantRequest(params), []);
  const restaurantFetchKey = JSON.stringify([
    route.page,
    route.page === "restaurants" ? restaurantRequest : null,
    restaurantsReloadKey,
  ]);
  const restaurantsLoading = (route.page === "restaurants" || route.page === "home") &&
    restaurantsResolvedKey !== restaurantFetchKey;
  const restaurantsError = restaurantsErrorState.key === restaurantFetchKey
    ? restaurantsErrorState.message
    : "";
  const [favorites, setFavorites] = useState([]);
  const [favoritesLoading, setFavoritesLoading] = useState(true);
  const [favoritesError, setFavoritesError] = useState("");
  const [favoritesReloadKey, setFavoritesReloadKey] = useState(0);
  const [favoritePending, setFavoritePending] = useState(null);
  const favoritesRequestVersion = useRef(0);

  const [cart, setCart] = useState([]);
  const [cartLoading, setCartLoading] = useState(false);
  const [cartLoadError, setCartLoadError] = useState("");
  const [cartNotice, setCartNotice] = useState(null);
  const cartMutationInFlight = useRef(false);
  const checkoutInFlight = useRef(false);
  const cartRefreshVersion = useRef(0);
  const [selectedVariation, setSelectedVariation] = useState(null);
  const [selectedVariationItemId, setSelectedVariationItemId] = useState(null);
  const [variationQuantity, setVariationQuantity] = useState(1);

  const [messages, setMessages] = useState([
    {
      role: "assistant",
      content: buildAssistantGreeting("your selected restaurant"),
    },
  ]);

  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [deliveryAddressRequest, setDeliveryAddressRequest] = useState(null);
  const [deliveryOrderReview, setDeliveryOrderReview] = useState(null);
  const [deliveryAddressDraft, setDeliveryAddressDraft] = useState({});
  const [deliveryAddressError, setDeliveryAddressError] = useState("");
  const [cartUpdating, setCartUpdating] =
    useState(false);
  const [notificationUnread, setNotificationUnread] = useState(0);

  useEffect(() => {
    if (!["restaurants", "restaurant-detail", "favorites"].includes(route.page)) {
      return undefined;
    }
    let active = true;
    const requestVersion = ++favoritesRequestVersion.current;
    apiRequest("/api/restaurants/favorites")
      .then(async (response) => {
        const data = await response.json().catch(() => null);
        if (!response.ok || !Array.isArray(data?.favorites)) {
          throw new Error(data?.detail || "Saved restaurants could not be loaded.");
        }
        if (active && requestVersion === favoritesRequestVersion.current) {
          setFavorites(data.favorites);
          setFavoritesError("");
        }
      })
      .catch((error) => {
        if (active && requestVersion === favoritesRequestVersion.current) {
          setFavorites([]);
          setFavoritesError(error.message || "Saved restaurants could not be loaded.");
        }
      })
      .finally(() => {
        if (active && requestVersion === favoritesRequestVersion.current) setFavoritesLoading(false);
      });
    return () => { active = false; };
  }, [authenticatedUser?.id, favoritesReloadKey, route.page]);

  useEffect(() => {
    if (!authenticatedUser?.id) {
      setNotificationUnread(0);
      return undefined;
    }
    let active = true;
    apiRequest("/api/notifications?limit=1")
      .then(async (response) => {
        const data = await response.json().catch(() => null);
        if (!response.ok || !data) return;
        if (active) setNotificationUnread(Number(data.unread) || 0);
      })
      .catch(() => {
        if (active) setNotificationUnread(0);
      });
    return () => {
      active = false;
    };
  }, [authenticatedUser?.id, path, route.page]);

  async function toggleFavorite(subdomain) {
    if (favoritePending || !subdomain) return;
    const saved = favorites.some((favorite) => favorite.subdomain === subdomain);
    favoritesRequestVersion.current += 1;
    setFavoritePending(subdomain);
    setFavoritesError("");
    try {
      const response = await apiRequest(
        `/api/restaurants/favorites/${encodeURIComponent(subdomain)}`,
        { method: saved ? "DELETE" : "PUT" },
      );
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        const detail = data?.detail;
        throw new Error(
          typeof detail === "string"
            ? detail
            : "Your saved restaurants could not be updated.",
        );
      }
      favoritesRequestVersion.current += 1;
      if (saved) {
        setFavorites((current) => current.filter((favorite) => favorite.subdomain !== subdomain));
      } else {
        const data = await response.json();
        if (!data?.favorite?.subdomain) throw new Error("The restaurant was not saved.");
        setFavorites((current) => [
          data.favorite,
          ...current.filter((favorite) => favorite.subdomain !== subdomain),
        ]);
      }
    } catch (error) {
      setFavoritesError(error.message || "Your saved restaurants could not be updated.");
    } finally {
      setFavoritePending(null);
    }
  }

  const [order, setOrder] = useState(null);
  const [detailOrderResult, setDetailOrderResult] = useState(null);
  const [deliveryTracking, setDeliveryTracking] = useState(null);
  const [trackingLoading, setTrackingLoading] = useState(false);
  const [trackingError, setTrackingError] = useState("");
  const [cancellingOrderId, setCancellingOrderId] = useState(null);
  const [reorderingOrderId, setReorderingOrderId] = useState(null);
  const [orderActionError, setOrderActionError] = useState("");
  const [placingOrder, setPlacingOrder] =
    useState(false);
  const [checkoutError, setCheckoutError] = useState("");
  const [paymentDetails, setPaymentDetails] = useState(null);
  const [paymentBusy, setPaymentBusy] = useState(false);
  const [paymentMessage, setPaymentMessage] = useState("");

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
  const deliveryAddressPreview = useMemo(() => {
    try {
      const raw = sessionStorage.getItem(`food_agent_delivery_address:${sessionId}`);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed?.recipient_name?.trim()) return null;
      return parsed;
    } catch {
      return null;
    }
  }, [sessionId, route.page]);
  const [appliedCoupon, setAppliedCoupon] = useState(() => {
    try {
      return sessionStorage.getItem(`food_agent_coupon:${sessionId}`) || "";
    } catch {
      return "";
    }
  });
  const [appliedLoyaltyPoints, setAppliedLoyaltyPoints] = useState(() => {
    try {
      const points = Number(sessionStorage.getItem(`food_agent_loyalty_points:${sessionId}`));
      return Number.isSafeInteger(points) && points > 0 ? points : 0;
    } catch {
      return 0;
    }
  });
  const [couponPreview, setCouponPreview] = useState(null);
  const [couponError, setCouponError] = useState("");
  const [loyaltyError, setLoyaltyError] = useState("");
  const pricingPreviewRequestRef = useRef(0);
  const initializedMenu = useRef(false);

  const activeRestaurantSubdomain =
    route.page === "restaurant-detail"
      ? route.subdomain
      : restaurantMetadata?.subdomain;
  const activeRestaurantContext =
    activeRestaurantSubdomain &&
    restaurantMetadata?.subdomain === activeRestaurantSubdomain
      ? {
          name: restaurantMetadata.restaurant_name || restaurantMetadata.name || restaurant,
          subdomain: activeRestaurantSubdomain,
        }
      : null;
  const deliveryRestaurantRef = useRef(null);
  const assistantRestaurantRef = useRef(null);
  useEffect(() => {
    const current = activeRestaurantContext?.subdomain || null;
    if (deliveryRestaurantRef.current && current && deliveryRestaurantRef.current !== current) {
      setDeliveryAddressRequest(null);
      setDeliveryOrderReview(null);
      setDeliveryAddressDraft({});
      setDeliveryAddressError("");
    }
    if (current) deliveryRestaurantRef.current = current;
  }, [activeRestaurantContext?.subdomain]);
  useEffect(() => {
    const current = activeRestaurantContext?.subdomain || null;
    if (!current || !activeRestaurantContext?.name || !restaurantMetadata) {
      return undefined;
    }
    const previous = assistantRestaurantRef.current;
    const switched = Boolean(previous && previous !== current);
    if (!previous || switched) {
      setMessages([
        {
          role: "assistant",
          content: buildAssistantGreeting(
            activeRestaurantContext.name,
            restaurantMetadata,
            { switched },
          ),
        },
      ]);
      setInput("");
      assistantRestaurantRef.current = current;
    }
    return undefined;
  }, [
    activeRestaurantContext?.subdomain,
    activeRestaurantContext?.name,
    restaurantMetadata?.subdomain,
    restaurantMetadata?.listing_type,
    restaurantMetadata?.item_count,
  ]);
  const cartRestaurantSubdomain = activeRestaurantContext?.subdomain;
  const cartForActiveRestaurant = useMemo(
    () => cartRestaurantSubdomain
      ? cart.filter((item) => item.restaurant_subdomain === cartRestaurantSubdomain)
      : [],
    [cart, cartRestaurantSubdomain],
  );

  const checkoutIntentStorageKey = `food_agent_checkout_intent:${sessionId}`;

  const cartItemCount = useMemo(
    () =>
      cartForActiveRestaurant.reduce(
        (total, item) =>
          total + Number(item.quantity || 0),
        0
      ),
    [cartForActiveRestaurant]
  );

  const subtotal = useMemo(
    () =>
      cartForActiveRestaurant.reduce(
        (total, item) =>
          total +
          Number(item.base_price || 0) *
            Number(item.quantity || 0),
        0
      ),
    [cartForActiveRestaurant]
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
      const haystack = [
        item.title,
        item.name,
        item.description,
        category,
        item.brand,
        item.cuisine,
        ...(Array.isArray(item.tags) ? item.tags : []),
        ...(Array.isArray(item.labels) ? item.labels : []),
        ...(Array.isArray(item.ingredients) ? item.ingredients : []),
        ...(Array.isArray(item.search_terms) ? item.search_terms : []),
      ]
        .filter(Boolean)
        .map((value) => String(value).toLowerCase());
      const matchesSearch =
        !query ||
        query.split(/\s+/).every((token) =>
          haystack.some((value) => value.includes(token)),
        );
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

  const syncCartFromAI = useCallback(async (
    currentSessionId,
    currentRestaurant,
    currentSubdomain,
  ) => {
    if (!currentRestaurant?.trim() || !currentSubdomain?.trim()) return false;

    const refreshVersion = ++cartRefreshVersion.current;
    setCartLoading(true);
    setCartLoadError("");
    try {
      const response = await fetchWithTimeout(
        `${AI_API}/api/chats/state?session_id=${encodeURIComponent(currentSessionId)}&restaurant_name=${encodeURIComponent(currentRestaurant)}&subdomain=${encodeURIComponent(currentSubdomain)}`
      );
      if (!response.ok) throw new Error("Cart state request failed.");

      const data = await response.json();
      if (refreshVersion !== cartRefreshVersion.current) return false;
      const backendCart = data?.cart ?? data?.[0]?.cart ?? data?.values?.cart;
      const state = data?.values ?? data?.[0] ?? data;
      setDeliveryAddressDraft((previous) =>
        reconcileCheckoutState({ draft: previous }, state).draft
      );
      setDeliveryAddressRequest((previous) =>
        reconcileCheckoutState({ request: previous }, state).request
      );
      setDeliveryOrderReview((previous) =>
        reconcileCheckoutState({ review: previous }, state).review
      );
      const syncedCart = normalizeCartLines(backendCart, currentSubdomain);
      if (!syncedCart) throw new Error("Invalid cart response.");
      setCart(syncedCart);
      return true;
    } catch {
      if (refreshVersion === cartRefreshVersion.current) {
        setCartLoadError("We couldn't refresh your saved cart. Your existing cart is still shown; try refreshing again.");
      }
      return false;
    } finally {
      if (refreshVersion === cartRefreshVersion.current) setCartLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initializedMenu.current) return undefined;
    initializedMenu.current = true;
    if (route.page === "restaurant-detail") return undefined;
    async function initializeApp() {
      const subdomain = getSavedRestaurantSubdomain();
      const loadedRestaurant = await loadMenu(subdomain);
      if (loadedRestaurant) {
        await syncCartFromAI(sessionId, loadedRestaurant, subdomain);
      } else {
        setCart([]);
      }
    }

    void initializeApp();
  }, [route.page, sessionId, syncCartFromAI]);

  useEffect(() => {
    if (route.page !== "restaurants" && route.page !== "home") return undefined;
    let active = true;
    const fetchKey = JSON.stringify([
      route.page,
      route.page === "restaurants" ? restaurantRequest : null,
      restaurantsReloadKey,
    ]);
    const params = new URLSearchParams();
    const limit = route.page === "home" ? 100 : 12;
    if (route.page === "restaurants") {
      Object.entries(restaurantRequest).forEach(([key, value]) => {
        if (value !== "" && value !== null && value !== undefined) params.set(key, String(value));
      });
      // Customer Restaurants tab must never list grocery/supermarket/convenience tenants.
      params.set("business_type", "restaurant");
    } else {
      params.set("sort", "name");
      // Home discovery is restaurant-first; grocery listings are loaded separately.
      params.set("business_type", "restaurant");
    }
    params.set("limit", String(limit));
    if (route.page === "home") params.set("offset", "0");
    async function loadRestaurantDiscovery() {
      try {
        const responses = await Promise.all([
          fetchWithTimeout(`${MENU_API}/restaurants?${params.toString()}`),
          ...(route.page === "home"
            ? [
                fetchWithTimeout(`${MENU_API}/restaurants?sort=rating&offset=0&limit=3&business_type=restaurant`),
                fetchWithTimeout(`${MENU_API}/restaurants?sort=name&offset=0&limit=24&business_type=grocery`),
              ]
            : []),
        ]);
        if (!responses[0].ok) throw new Error("Restaurant listing is unavailable.");
        const data = await responses[0].json();
        if (!Array.isArray(data?.restaurants) || !Number.isInteger(data?.total)) throw new Error("Restaurant listing could not be verified.");
        let ratedRestaurants = [];
        let groceryListings = [];
        if (route.page === "home") {
          if (!responses[1].ok) throw new Error("Restaurant ratings are unavailable.");
          const ratedData = await responses[1].json();
          if (!Array.isArray(ratedData?.restaurants)) throw new Error("Restaurant ratings could not be verified.");
          ratedRestaurants = ratedData.restaurants;
              if (responses[2]?.ok) {
            const groceryData = await responses[2].json();
            if (Array.isArray(groceryData?.restaurants)) {
              const seenNames = new Set();
              const preferred = [...groceryData.restaurants].sort((left, right) => {
                const leftManual = String(left.subdomain || "").startsWith("manual-") ? 0 : 1;
                const rightManual = String(right.subdomain || "").startsWith("manual-") ? 0 : 1;
                return leftManual - rightManual || String(left.name || "").localeCompare(String(right.name || ""));
              });
              groceryListings = preferred.filter((entry) => {
                const key = String(entry?.name || entry?.subdomain || "").toLowerCase();
                if (!key || seenNames.has(key)) return false;
                seenNames.add(key);
                return true;
              });
            }
          }
        }
        let groceryProducts = [];
        if (route.page === "home" && groceryListings.length) {
          const productResponses = await Promise.all(
            groceryListings.slice(0, 3).map((entry) =>
              fetchWithTimeout(
                `${MENU_API}/products?subdomain=${encodeURIComponent(entry.subdomain)}&available_only=false`,
              ).catch(() => null),
            ),
          );
          const seenProductKeys = new Set();
          for (const response of productResponses) {
            if (!response?.ok) continue;
            const payload = await response.json().catch(() => null);
            for (const item of payload?.products || []) {
              const key = `${item.subdomain}:${item.id}`;
              if (seenProductKeys.has(key)) continue;
              seenProductKeys.add(key);
              groceryProducts.push(item);
              if (groceryProducts.length >= 8) break;
            }
            if (groceryProducts.length >= 8) break;
          }
        }
        if (active) {
          // Defense in depth: customer restaurant discovery never renders grocery tenants.
          const restaurantRows = (data.restaurants || []).filter(
            (entry) =>
              String(entry?.business_type || "restaurant").toLowerCase() ===
              "restaurant",
          );
          const leakedGroceryCount =
            (data.restaurants || []).length - restaurantRows.length;
          setRestaurants(restaurantRows);
          setRestaurantsTotal(Math.max(0, Number(data.total) - leakedGroceryCount));
          setRestaurantFacets({
            cities: Array.isArray(data.facets?.cities) ? data.facets.cities : [],
            cuisines: Array.isArray(data.facets?.cuisines) ? data.facets.cuisines : [],
            localities: Array.isArray(data.facets?.localities) ? data.facets.localities : [],
          });
          if (route.page === "home") {
            setTopRatedRestaurants(ratedRestaurants);
            setHomeGroceryListings(groceryListings);
            setHomeGroceryProducts(groceryProducts);
          }
        }
      } catch {
        if (active) {
          setRestaurants([]);
          if (route.page === "home") {
            setTopRatedRestaurants([]);
            setHomeGroceryListings([]);
            setHomeGroceryProducts([]);
          }
          setRestaurantsErrorState({ key: fetchKey, message: "Could not load restaurants. Please try again." });
        }
      } finally {
        if (active) setRestaurantsResolvedKey(fetchKey);
      }
    }
    void loadRestaurantDiscovery();
    return () => { active = false; };
  }, [restaurantsReloadKey, route.page, restaurantRequest]);

  useEffect(() => {
    if (route.page !== "restaurant-detail") return undefined;
    let active = true;
    async function loadSelectedRestaurant() {
      const loadedRestaurant = await loadMenu(route.subdomain, true);
      if (active && loadedRestaurant) await syncCartFromAI(sessionId, loadedRestaurant, route.subdomain);
      else if (active) setCart([]);
    }
    void loadSelectedRestaurant();
    return () => { active = false; };
  }, [route.page, route.subdomain, sessionId, syncCartFromAI]);

  const activeDish = route.page === "dish"
    ? menu.find((item) => String(item.id) === String(route.itemId)) || null
    : null;
  const activeDishVariations = Array.isArray(activeDish?.variations) ? activeDish.variations : [];
  const activeDishVariation = String(selectedVariationItemId) === String(route.itemId)
    ? selectedVariation
    : activeDishVariations[0] || null;
  const activeDishRemainingQuantity = activeDish
    ? getRemainingCartQuantity(activeDish, activeDishVariation)
    : MAX_CART_LINE_QUANTITY;

  useEffect(() => {
    if (route.page !== "order-detail") return undefined;
    if (detailOrderResult?.orderId === route.orderId && Array.isArray(detailOrderResult.order?.timeline)) return undefined;

    let active = true;
    apiRequest(`/api/orders/${encodeURIComponent(route.orderId)}`)
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error("We couldn’t find this order.");
        if (active) setDetailOrderResult({ orderId: route.orderId, order: data, error: "" });
      })
      .catch((error) => { if (active) setDetailOrderResult({ orderId: route.orderId, order: null, error: error.message || "Order details are unavailable." }); });
    return () => { active = false; };
  }, [route.page, route.orderId, order, detailOrderResult]);

  const detailOrder = detailOrderResult && detailOrderResult.orderId === route.orderId && detailOrderResult.order
    ? detailOrderResult.order
    : order && order.order_id === route.orderId && Array.isArray(order.items) ? order : null;
  const detailOrderError = detailOrderResult && detailOrderResult.orderId === route.orderId ? detailOrderResult.error : "";
  const detailOrderLoading = route.page === "order-detail" && !detailOrder && !detailOrderError;

  useEffect(() => {
    if (route.page !== "order-detail" || !route.orderId || detailOrder?.payment_method !== "online") {
      setPaymentDetails(null);
      return undefined;
    }
    let active = true;
    apiRequest(`/api/payments/orders/${encodeURIComponent(route.orderId)}`)
      .then(async (response) => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error("Payment status is unavailable.");
        if (active) {
          setPaymentDetails(data);
          if (data.order_status) {
            setDetailOrderResult((previous) => previous?.orderId === route.orderId && previous.order
              ? { ...previous, order: { ...previous.order, status: data.order_status, payment_status: data.payment_status } }
              : previous);
          }
        }
      })
      .catch(() => { if (active) setPaymentMessage("Payment status is temporarily unavailable."); });
    return () => { active = false; };
  }, [route.page, route.orderId, detailOrder?.payment_method]);

  const refreshOrderDetail = useCallback(async () => {
    if (route.page !== "order-detail" || !route.orderId) return;
    const response = await apiRequest(`/api/orders/${encodeURIComponent(route.orderId)}`);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error("Order details are unavailable.");
    setDetailOrderResult({ orderId: route.orderId, order: data, error: "" });
    setOrder((previous) => previous?.order_id === route.orderId ? data : previous);
  }, [route.page, route.orderId]);

  const refreshDeliveryTracking = useCallback(async () => {
    if (route.page !== "order-detail" || !route.orderId) return;
    setTrackingLoading(true);
    setTrackingError("");
    try {
      const response = await apiRequest(`/api/operations/orders/${encodeURIComponent(route.orderId)}/delivery-tracking`);
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Delivery tracking is unavailable.");
      setDeliveryTracking(data);
    } catch (error) {
      setTrackingError(error.message || "Delivery tracking is unavailable.");
    } finally {
      setTrackingLoading(false);
    }
  }, [route.page, route.orderId]);

  useEffect(() => {
    setDeliveryTracking(null);
    setTrackingError("");
    if (route.page === "order-detail") void refreshDeliveryTracking();
  }, [route.page, route.orderId, refreshDeliveryTracking]);

  async function loadMenu(subdomain = getSavedRestaurantSubdomain(), restaurantDetails = false) {
    try {
      setLoadingMenu(true);
      setMenuError("");

      const response = await fetchWithTimeout(
        restaurantDetails
          ? `${MENU_API}/restaurants/${encodeURIComponent(subdomain)}`
          : `${MENU_API}/?subdomain=${encodeURIComponent(subdomain)}`
      );

      if (!response.ok) {
        throw new Error("Menu request failed.");
      }

      const data = await response.json();
      const restaurantName = data?.restaurant_name || data?.name;
      const validEnvelope =
        data &&
        typeof data === "object" &&
        data.subdomain === subdomain &&
        typeof restaurantName === "string" &&
        restaurantName.trim() &&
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
      setRestaurant(restaurantName.trim());
      setRestaurantMetadata(data);
      try {
        localStorage.setItem(SELECTED_RESTAURANT_STORAGE_KEY, data.subdomain);
      } catch {
        // In-memory verified menu identity remains available for this page load.
      }

      // Successful empty catalogs (including demo discovery listings) are not API failures.
      // MenuPage renders an honest empty/demo state from restaurantMetadata + items.

      return restaurantName.trim();
    } catch (error) {
      console.warn("Restaurant menu verification failed.");
      setMenu([]);
      setRestaurantMetadata(null);
      const detail =
        error instanceof Error && error.message
          ? error.message
          : "Could not verify the restaurant menu. Please try again later.";
      // Keep timeout/network wording distinct from an empty catalog success path.
      setMenuError(
        /timed out/i.test(detail)
          ? "The menu request timed out. Please try again."
          : /failed to fetch|networkerror|load failed/i.test(detail)
            ? "The menu service could not be reached. Please try again."
            : detail === "Menu request failed." ||
                detail === "Menu identity or contents could not be verified."
              ? "Could not verify the restaurant menu. Please try again later."
              : detail,
      );
      return null;
    } finally {
      setLoadingMenu(false);
    }
  }

  async function manualCartRequest(
    endpoint,
    item,
    quantity = 1
  ) {
    if (cartMutationInFlight.current || checkoutInFlight.current) return false;
    if (endpoint !== "clear" && (!Number.isSafeInteger(quantity) || quantity <= 0 || (endpoint === "add" && quantity > MAX_CART_LINE_QUANTITY))) {
      setCartNotice({ kind: "error", message: `Choose a positive whole number${endpoint === "add" ? ` up to ${MAX_CART_LINE_QUANTITY}` : ""}.` });
      return false;
    }

    let restaurantContext = activeRestaurantContext;
    try {
      if (!restaurantContext) {
        setCartNotice({ kind: "error", message: "Select a verified restaurant before updating your cart." });
        return false;
      }
      let currentQuantity = 0;
      if (endpoint === "add") {
        const itemId = item?.item_id ?? item?.id;
        const variationId = canonicalVariationId(item, itemId);
        currentQuantity = cartForActiveRestaurant.find((line) =>
          String(line.item_id) === String(itemId) &&
          canonicalVariationId(line, line.item_id) === variationId
        )?.quantity || 0;
        if (currentQuantity + quantity > MAX_CART_LINE_QUANTITY) {
          setCartNotice({ kind: "error", message: `Each menu item is limited to ${MAX_CART_LINE_QUANTITY} units per cart line.` });
          return false;
        }
      }

      cartMutationInFlight.current = true;
      cartRefreshVersion.current += 1;
      setCartUpdating(true);
      setCartLoading(false);
      setCartLoadError("");
      setCartNotice(null);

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
            restaurant_name: restaurantContext.name,
            subdomain: restaurantContext.subdomain,
            ...(endpoint === "clear" ? {} : {
              item_id: item?.item_id || item?.id || null,
              title: item?.title || null,
              quantity,
              variation_id: canonicalVariationId(item, item?.item_id || item?.id),
            }),
          }),
        }
      );

      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(friendlyCartError(response.status, data?.detail));
      }

      if (!data?.success) throw new Error(friendlyCartError(0, null));
      const updatedCart = normalizeCartLines(data.cart, restaurantContext.subdomain);
      if (updatedCart) {
        setCart(updatedCart);
        setDeliveryOrderReview(null);
      } else if (!await syncCartFromAI(sessionId, restaurantContext.name, restaurantContext.subdomain)) {
        setCartNotice({
          kind: "warning",
          message: "Your change was saved, but we couldn't refresh the cart. Refresh the cart to confirm.",
          canRefresh: true,
        });
        return true;
      }

      const itemName = item?.title || "your cart";
      const successMessage = endpoint === "clear"
        ? "Your cart is now empty."
        : endpoint === "remove" && quantity >= Number(item?.quantity || 0)
          ? `${itemName} was removed from your cart.`
          : endpoint === "remove" || (endpoint === "add" && currentQuantity > 0)
            ? `Quantity updated for ${itemName}.`
            : `${itemName} was added to your cart.`;
      setCartNotice({ kind: "success", message: successMessage });
      return true;
    } catch (error) {
      const refreshed = restaurantContext
        ? await syncCartFromAI(sessionId, restaurantContext.name, restaurantContext.subdomain)
        : false;
      const baseMessage = error instanceof TypeError
        ? "We couldn't reach the cart service. Your saved cart may have changed."
        : error.message || friendlyCartError(0, null);
      setCartNotice({
        kind: "error",
        message: refreshed
          ? `${baseMessage} We refreshed your saved cart; review it before retrying.`
          : `${baseMessage} We couldn't confirm the saved cart; refresh it before retrying.`,
        canRefresh: !refreshed && Boolean(restaurantContext),
      });
      return false;
    } finally {
      cartMutationInFlight.current = false;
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

  function getRemainingCartQuantity(item, variation = item?.variation) {
    const itemId = item?.item_id ?? item?.id;
    const variationId = canonicalVariationId({ ...item, variation }, itemId);
    const currentQuantity = cartForActiveRestaurant.find((line) =>
      String(line.item_id) === String(itemId) &&
      canonicalVariationId(line, line.item_id) === variationId
    )?.quantity || 0;
    return Math.max(0, MAX_CART_LINE_QUANTITY - Number(currentQuantity));
  }

  function openItemDetails(item) {
    const variations = getItemVariations(item);
    setSelectedVariation(variations[0] || null);
    setSelectedVariationItemId(item.id);
    setVariationQuantity(1);
    navigate(`/menu/${encodeURIComponent(item.id)}`);
  }

  function handleMenuAdd(item) {
    const variations = getItemVariations(item);
    // Only force the detail picker when the customer must choose among options.
    if (variations.length > 1) {
      openItemDetails(item);
      return;
    }
    const selectedItem = variations.length === 1
      ? { ...item, variation: variations[0] }
      : item;
    return addToCart(selectedItem);
  }

  async function addFromDetails(item, quantity) {
    const itemVariation = String(selectedVariationItemId) === String(item.id)
      ? selectedVariation
      : getItemVariations(item)[0] || null;
    const selectedItem = itemVariation
      ? { ...item, variation: itemVariation }
      : item;
    const added = await addToCart(selectedItem, quantity);
    // Stay on the dish page when more units can still be added so customers can
    // keep increasing quantity without bouncing through the cart each time.
    if (added && getRemainingCartQuantity(selectedItem) < 1) {
      navigate("/cart");
    }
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
    return manualCartRequest("clear", null, 0);
  }

  async function sendMessage(event, directMessage = null) {
    if (event) {
      event.preventDefault();
    }

    const message = (
      directMessage !== null ? directMessage : input
    ).trim();

    if (!message || sending) return;

    const restaurantContext = activeRestaurantContext;
    if (!restaurantContext) {
      setMessages((previous) => [
        ...previous,
        { role: "assistant", content: "Select a verified restaurant before using the food assistant." },
      ]);
      return;
    }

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
            restaurant_name: restaurantContext.name,
            subdomain: restaurantContext.subdomain,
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

            if (data?.type === "delivery_address_request") {
              cartRefreshVersion.current += 1;
              setDeliveryAddressRequest({ missing_fields: data.missing_fields || [] });
              setDeliveryOrderReview(null);
              continue;
            }
            if (data?.type === "delivery_address_review" && data?.review) {
              cartRefreshVersion.current += 1;
              setDeliveryAddressRequest(null);
              setDeliveryOrderReview(data.review);
              continue;
            }
            if (data?.type === "checkout_success") {
              cartRefreshVersion.current += 1;
              const reconciled = clearCheckoutState();
              setDeliveryAddressRequest(reconciled.request);
              setDeliveryOrderReview(reconciled.review);
              setDeliveryAddressDraft(reconciled.draft);
              continue;
            }
            if (data?.type === "delivery_address_cancelled") {
              cartRefreshVersion.current += 1;
              const reconciled = clearCheckoutState();
              setDeliveryAddressRequest(reconciled.request);
              setDeliveryOrderReview(reconciled.review);
              setDeliveryAddressDraft(reconciled.draft);
              continue;
            }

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
      if (/order\s+.+\s+confirmed/i.test(assistantText)) {
        setDeliveryOrderReview(null);
        setDeliveryAddressRequest(null);
        setDeliveryAddressDraft({});
      }

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content:
            assistantText ||
            "I received your request, but I couldn't format the AI response.",
        },
      ]);

      void syncCartFromAI(sessionId, restaurantContext.name, restaurantContext.subdomain);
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

  async function saveChatDeliveryAddress(address) {
    setDeliveryAddressError("");
    cartRefreshVersion.current += 1;
    const context = activeRestaurantContext;
    if (!context) {
      setDeliveryAddressError("Select the same restaurant to continue this order.");
      return false;
    }
    try {
      const response = await apiRequest("/api/chats/delivery-address", {
        method: "PATCH",
        body: JSON.stringify({
          session_id: sessionId,
          restaurant_name: context.name,
          subdomain: context.subdomain,
          address,
        }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        const invalid = data?.detail?.invalid_fields;
        if (Array.isArray(invalid)) {
          setDeliveryAddressError(`Please correct: ${invalid.join(", ")}.`);
        } else {
          setDeliveryAddressError(data?.detail?.message || data?.detail || "Delivery details could not be saved.");
        }
        return false;
      }
      setDeliveryAddressDraft(data.draft || {});
      setDeliveryOrderReview(null);
      setDeliveryAddressRequest(data.complete ? null : { missing_fields: data.missing_fields || [] });
      if (data.complete) void sendMessage(null, "Please prepare my order review.");
      return true;
    } catch {
      setDeliveryAddressError("Delivery details could not be saved. Please try again.");
      return false;
    }
  }

  async function cancelChatCheckout() {
    const context = activeRestaurantContext;
    if (!context) {
      setCartNotice({
        kind: "error",
        message: "Checkout could not be cancelled because the restaurant could not be verified. Your checkout is still active.",
      });
      return false;
    }
    cartRefreshVersion.current += 1;
    try {
      const response = await apiRequest("/api/chats/checkout/cancel", {
        method: "POST",
        body: JSON.stringify({
          session_id: sessionId,
          restaurant_name: context.name,
          subdomain: context.subdomain,
        }),
      });
      if (!response.ok) {
        throw new Error("Checkout cancellation was rejected.");
      }
    } catch {
      setCartNotice({
        kind: "error",
        message: "Checkout could not be cancelled. Your secure checkout is still active; please try again.",
      });
      return false;
    }
    const reconciled = clearCheckoutState();
    setDeliveryAddressRequest(reconciled.request);
    setDeliveryOrderReview(reconciled.review);
    setDeliveryAddressDraft(reconciled.draft);
    setDeliveryAddressError("");
    return true;
  }


  async function placeOrder(deliveryAddress, paymentMethod = "cash_on_delivery") {
    if (
      cartForActiveRestaurant.length === 0 ||
      placingOrder ||
      checkoutInFlight.current
    ) {
      return;
    }

    if (cartMutationInFlight.current) {
      setCheckoutError("Please wait for your cart update to finish before placing the order.");
      return;
    }

    try {
      const restaurantContext = activeRestaurantContext;
      if (!restaurantContext) {
        setCheckoutError("Select a verified restaurant before checking out.");
        return;
      }
      if (!deliveryAddress || typeof deliveryAddress !== "object") {
        setCheckoutError("Enter your delivery details before placing the order.");
        return;
      }
      checkoutInFlight.current = true;
      setPlacingOrder(true);
      setCheckoutError("");

      const checkoutFingerprint = {
        restaurant: restaurantContext.name,
        subdomain: restaurantContext.subdomain,
        items: cartForActiveRestaurant
          .map((item) => ({
            itemKey: item.item_key || item.key,
            itemId: item.item_id || item.itemId,
            quantity: Number(item.quantity || 0),
            variationId: item.variation_id || item.variationId || null,
          }))
          .sort((left, right) => String(left.itemKey).localeCompare(String(right.itemKey))),
      };
      checkoutFingerprint.paymentMethod = paymentMethod;
      if (appliedCoupon) checkoutFingerprint.couponCode = appliedCoupon;
      if (appliedLoyaltyPoints > 0) checkoutFingerprint.loyaltyPoints = appliedLoyaltyPoints;
      const cartFingerprint = JSON.stringify(checkoutFingerprint);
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
        checkoutIntent.addressFingerprint !== JSON.stringify(deliveryAddress) ||
        (checkoutIntent.couponCode || null) !== (appliedCoupon || null) ||
        (checkoutIntent.loyaltyPoints || 0) !== appliedLoyaltyPoints ||
        typeof checkoutIntent.idempotencyKey !== "string"
      ) {
        checkoutIntent = {
          cartFingerprint,
          addressFingerprint: JSON.stringify(deliveryAddress),
          couponCode: appliedCoupon || null,
          loyaltyPoints: appliedLoyaltyPoints,
          idempotencyKey: crypto.randomUUID(),
        };
        sessionStorage.setItem(
          checkoutIntentStorageKey,
          JSON.stringify(checkoutIntent)
        );
      }

      const checkoutBody = {
        confirm: true,
        payment_method: paymentMethod,
        delivery_address: Object.fromEntries(
          Object.entries(deliveryAddress).filter(([key]) => key !== "substitution_preference")
        ),
        substitution_preference: ["allow", "ask_customer", "reject"].includes(
          deliveryAddress.substitution_preference
        )
          ? deliveryAddress.substitution_preference
          : "ask_customer",
      };
      if (appliedCoupon) checkoutBody.coupon_code = appliedCoupon;
      if (appliedLoyaltyPoints > 0) checkoutBody.loyalty_points = appliedLoyaltyPoints;
      const response = await fetchWithTimeout(
        "/api/cart/checkout",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Idempotency-Key": checkoutIntent.idempotencyKey,
          },
          body: JSON.stringify(checkoutBody),
        }
      );

      const data = await response.json().catch(() => null);

      if (!response.ok) {
        if (response.headers.get("X-Checkout-Intent-Completed") === "true") {
          sessionStorage.removeItem(checkoutIntentStorageKey);
        }
        const detail = typeof data?.detail === "string" ? data.detail : data?.detail?.message;
        throw new Error(
          response.status >= 500
            ? friendlyCartError(response.status, data?.detail, "checkout")
            : detail || friendlyCartError(response.status, data?.detail, "checkout")
        );
      }

      if (
        !data ||
        typeof data !== "object" ||
        data.success !== true ||
        typeof data.order_id !== "string" ||
        !data.order_id.trim() ||
        data.status !== (paymentMethod === "online" ? "payment_pending" : "confirmed") ||
        typeof data.subtotal !== "number" ||
        !Number.isFinite(data.subtotal) ||
        data.subtotal < 0
      ) {
        throw new Error(
          "The ordering service did not confirm this order. Your cart is still saved; please retry safely."
        );
      }

      sessionStorage.removeItem(checkoutIntentStorageKey);
      sessionStorage.removeItem(`food_agent_delivery_address:${sessionId}`);
      clearPricingSelection();

      const confirmedOrder = {
        ...data,
        order_id: data.order_id.trim(),
      };
      if (paymentMethod === "online") {
        setPaymentDetails(null);
        setPaymentMessage("");
        try {
          const paymentResponse = await apiRequest(`/api/payments/orders/${encodeURIComponent(confirmedOrder.order_id)}/attempts`, {
            method: "POST",
            headers: { "Idempotency-Key": checkoutIntent.idempotencyKey },
          });
          const paymentAttempt = await paymentResponse.json().catch(() => ({}));
          if (!paymentResponse.ok) throw new Error(paymentAttempt.detail || "Payment setup is unavailable.");
          setPaymentDetails(paymentAttempt);
        } catch (paymentError) {
          setPaymentMessage(paymentError.message || "Payment setup is unavailable. Retry from order details.");
        }
      }
      const reconciledCheckout = clearCheckoutState();
      setDeliveryAddressRequest(reconciledCheckout.request);
      setDeliveryOrderReview(reconciledCheckout.review);
      setDeliveryAddressDraft(reconciledCheckout.draft);
      setDeliveryAddressError("");
      setOrder(confirmedOrder);

      const reconciledCart = normalizeCartLines(data.cart, restaurantContext.subdomain);
      if (reconciledCart) {
        setCart(reconciledCart);
        setCartLoadError("");
      } else if (!await syncCartFromAI(sessionId, restaurantContext.name, restaurantContext.subdomain)) {
        setCartNotice({
          kind: "warning",
          message: "Your order is confirmed, but we couldn't refresh the remaining cart. Check your cart before ordering again.",
          canRefresh: true,
        });
      }

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: paymentMethod === "online"
            ? `Your order ${confirmedOrder.order_id} is saved and waiting for verified payment. Your total is ₹${Number(confirmedOrder.final_total ?? confirmedOrder.subtotal).toFixed(2)}.`
            : `Your order ${confirmedOrder.order_id} has been confirmed! 🎉 Your total is ₹${Number(confirmedOrder.final_total ?? confirmedOrder.subtotal).toFixed(2)}.`,
        },
      ]);
      navigate(`/orders/${encodeURIComponent(confirmedOrder.order_id)}`);
    } catch (error) {
      setCheckoutError(error instanceof TypeError
        ? "We couldn't reach checkout. Your cart is saved; please retry safely."
        : error.message || friendlyCartError(0, null, "checkout"));
    } finally {
      checkoutInFlight.current = false;
      setPlacingOrder(false);
    }

  }

  async function startOrderPayment(orderId) {
    setPaymentBusy(true);
    setPaymentMessage("");
    try {
      const current = paymentDetails;
      const openRazorpay = async (attempt) => {
        const RazorpayConstructor = window.Razorpay || await new Promise((resolve, reject) => {
          const script = document.createElement("script");
          script.src = "https://checkout.razorpay.com/v1/checkout.js";
          script.onload = () => resolve(window.Razorpay);
          script.onerror = () => reject(new Error("Payment checkout could not be loaded."));
          document.body.appendChild(script);
        });
        const checkout = new RazorpayConstructor({ key: attempt.public_key, order_id: attempt.provider_order_id, amount: Math.round(Number(attempt.amount) * 100), currency: attempt.currency, name: "Food Ordering", handler: async (result) => {
          try {
            const verifyResponse = await apiRequest(`/api/payments/orders/${encodeURIComponent(orderId)}/verify`, { method: "POST", body: JSON.stringify({ provider_order_id: result.razorpay_order_id, payment_id: result.razorpay_payment_id, signature: result.razorpay_signature }) });
            const verified = await verifyResponse.json().catch(() => ({}));
            if (!verifyResponse.ok) throw new Error(verified.detail || "Payment is awaiting server verification.");
            setPaymentDetails(verified);
            await refreshOrderDetail();
          } catch (verifyError) { setPaymentMessage(verifyError.message || "Payment is awaiting server verification."); }
        } });
        checkout.open();
      };
      if (!current?.provider_order_id) {
        const attemptResponse = await apiRequest(`/api/payments/orders/${encodeURIComponent(orderId)}/attempts`, {
          method: "POST",
          headers: { "Idempotency-Key": crypto.randomUUID() },
        });
        const attempt = await attemptResponse.json().catch(() => ({}));
        if (!attemptResponse.ok) throw new Error(attempt.detail || "Payment could not be started.");
        setPaymentDetails(attempt);
        if (attempt.provider === "test") return;
        if (attempt.provider === "razorpay") await openRazorpay(attempt);
        return;
      }
      if (current.provider === "razorpay") await openRazorpay(current);
    } catch (error) {
      setPaymentMessage(error.message || "Payment could not be started.");
    } finally {
      setPaymentBusy(false);
    }
  }

  async function completeSandboxPayment(orderId, success) {
    setPaymentBusy(true);
    setPaymentMessage("");
    try {
      const response = await apiRequest(`/api/payments/orders/${encodeURIComponent(orderId)}/test-result`, { method: "POST", body: JSON.stringify({ success }) });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "Payment could not be verified.");
      setPaymentDetails(result);
      await refreshOrderDetail();
    } catch (error) { setPaymentMessage(error.message || "Payment could not be verified."); }
    finally { setPaymentBusy(false); }
  }

  const requestPricingPreview = useCallback(async ({
    couponCode = appliedCoupon,
    loyaltyPoints = appliedLoyaltyPoints,
  } = {}) => {
    const requestVersion = ++pricingPreviewRequestRef.current;
    const body = {};
    if (couponCode) body.coupon_code = couponCode;
    if (loyaltyPoints > 0) body.loyalty_points = loyaltyPoints;
    if (!body.coupon_code && !body.loyalty_points) return null;
    const headers = {};
    try {
      const checkoutIntent = JSON.parse(
        sessionStorage.getItem(checkoutIntentStorageKey) || "null",
      );
      if (
        checkoutIntent?.couponCode === (couponCode || null) &&
        (checkoutIntent?.loyaltyPoints || 0) === loyaltyPoints &&
        typeof checkoutIntent?.idempotencyKey === "string"
      ) {
        headers["Idempotency-Key"] = checkoutIntent.idempotencyKey;
      }
    } catch {
      // The preview remains safe without a retry key when stored checkout state is malformed.
    }
    try {
      const response = await apiRequest("/api/offers/validate", {
        method: "POST",
        headers,
        body: JSON.stringify(body),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = typeof data?.detail === "string" ? data.detail : data?.detail?.message;
        throw new Error(detail || "The selected checkout discounts could not be validated.");
      }
      if (
        (data?.coupon_code !== null && typeof data?.coupon_code !== "string") ||
        !data.price_breakdown ||
        !Number.isSafeInteger(data.price_breakdown.loyalty_points_redeemed) ||
        ![
          "item_subtotal",
          "eligible_subtotal",
          "promotion_discount",
          "loyalty_discount",
          "final_total",
        ].every((field) => Number.isFinite(Number(data.price_breakdown[field])))
      ) {
        throw new Error("The offers service returned an invalid price preview.");
      }
      if (requestVersion !== pricingPreviewRequestRef.current) return null;
      return data;
    } catch (error) {
      if (requestVersion === pricingPreviewRequestRef.current) throw error;
      return null;
    }
  }, [appliedCoupon, appliedLoyaltyPoints, checkoutIntentStorageKey]);

  async function applyCoupon(code) {
    setCouponError("");
    try {
      const data = await requestPricingPreview({ couponCode: code });
      if (!data) return false;
      setAppliedCoupon(data.coupon_code);
      setCouponPreview(data);
      sessionStorage.setItem(`food_agent_coupon:${sessionId}`, data.coupon_code);
      return true;
    } catch (error) {
      setCouponError(error.message || "This coupon could not be applied.");
      return false;
    }
  }

  async function applyLoyaltyPoints(points) {
    setLoyaltyError("");
    try {
      const normalizedPoints = Number(points);
      if (!Number.isSafeInteger(normalizedPoints) || normalizedPoints <= 0) {
        throw new Error("Enter a positive whole number of loyalty points.");
      }
      const data = await requestPricingPreview({ loyaltyPoints: normalizedPoints });
      if (!data) return false;
      setAppliedLoyaltyPoints(normalizedPoints);
      setCouponPreview(data);
      sessionStorage.setItem(
        `food_agent_loyalty_points:${sessionId}`,
        String(normalizedPoints),
      );
      return true;
    } catch (error) {
      setLoyaltyError(error.message || "The selected points could not be validated.");
      return false;
    }
  }

  async function removeCoupon() {
    setAppliedCoupon("");
    sessionStorage.removeItem(`food_agent_coupon:${sessionId}`);
    setCouponError("");
    if (appliedLoyaltyPoints > 0) {
      try {
        const data = await requestPricingPreview({
          couponCode: null,
          loyaltyPoints: appliedLoyaltyPoints,
        });
        if (data) setCouponPreview(data);
      } catch (error) {
        setLoyaltyError(error.message || "The selected points could not be validated.");
      }
    } else {
      ++pricingPreviewRequestRef.current;
      setCouponPreview(null);
    }
  }

  async function removeLoyaltyPoints() {
    setAppliedLoyaltyPoints(0);
    sessionStorage.removeItem(`food_agent_loyalty_points:${sessionId}`);
    setLoyaltyError("");
    if (appliedCoupon) {
      try {
        const data = await requestPricingPreview({
          couponCode: appliedCoupon,
          loyaltyPoints: 0,
        });
        if (data) setCouponPreview(data);
      } catch (error) {
        setCouponError(error.message || "This coupon could not be revalidated.");
      }
    } else {
      ++pricingPreviewRequestRef.current;
      setCouponPreview(null);
    }
  }

  useEffect(() => {
    if (!appliedCoupon && appliedLoyaltyPoints <= 0) return undefined;
    if (
      couponPreview?.coupon_code === (appliedCoupon || null) &&
      Number(couponPreview?.price_breakdown?.loyalty_points_redeemed || 0) ===
        appliedLoyaltyPoints
    ) return undefined;
    let active = true;
    requestPricingPreview().then((data) => {
      if (active && data) setCouponPreview(data);
    }).catch((error) => {
      if (!active) return;
      if (appliedCoupon) setCouponError(error.message || "This coupon could not be revalidated.");
      if (appliedLoyaltyPoints > 0) setLoyaltyError(error.message || "The selected points could not be revalidated.");
    });
    return () => { active = false; };
  }, [appliedCoupon, appliedLoyaltyPoints, couponPreview, requestPricingPreview]);

  function clearPricingSelection() {
    ++pricingPreviewRequestRef.current;
    setAppliedCoupon("");
    setAppliedLoyaltyPoints(0);
    setCouponPreview(null);
    setCouponError("");
    setLoyaltyError("");
    sessionStorage.removeItem(`food_agent_coupon:${sessionId}`);
    sessionStorage.removeItem(`food_agent_loyalty_points:${sessionId}`);
  }

  async function reorderFromHistory(orderId) {
    if (!orderId || reorderingOrderId === orderId) {
      return false;
    }

    try {
      setOrderActionError("");
      setReorderingOrderId(orderId);

      const response = await apiRequest(
        `/api/orders/${encodeURIComponent(orderId)}/reorder`,
        { method: "POST" },
      );
      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        const detail =
          typeof data?.detail === "string"
            ? data.detail
            : data?.detail?.message;
        throw new Error(
          detail ||
            "Those items could not be reordered from the current menu. Please review the menu and try again.",
        );
      }

      if (!data?.success || !data?.cart) {
        throw new Error(
          "The reorder service did not confirm your cart update. No payment was started.",
        );
      }

      const subdomain =
        typeof data.subdomain === "string" ? data.subdomain.trim() : "";
      const restaurantName =
        typeof data.restaurant_name === "string"
          ? data.restaurant_name.trim()
          : "";
      if (!subdomain) {
        throw new Error(
          "The reorder restaurant identity could not be verified. Your cart was not changed.",
        );
      }

      const updatedCart = normalizeCartLines(data.cart, subdomain);
      if (!updatedCart) {
        throw new Error(
          "The reordered cart response was invalid. No payment was started.",
        );
      }

      setCart(updatedCart);
      if (restaurantName) {
        setRestaurant(restaurantName);
      }
      try {
        localStorage.setItem(SELECTED_RESTAURANT_STORAGE_KEY, subdomain);
      } catch {
        // In-memory cart still uses the verified subdomain for this session.
      }
      await loadMenu(subdomain);
      setCartNotice({
        kind: "info",
        message:
          "Your previous items were added using today's menu and prices. Review your cart before checkout.",
      });
      navigate("/cart");
      return true;
    } catch (error) {
      console.warn("Order reorder request failed.");
      setOrderActionError(
        error.message ||
          "Those items could not be reordered. Please try again.",
      );
      return false;
    } finally {
      setReorderingOrderId(null);
    }
  }

  async function cancelOrder(targetOrder = order) {
    if (!targetOrder || cancellingOrderId === targetOrder.order_id) {
      return;
    }

    try {
      setOrderActionError("");
      setCancellingOrderId(targetOrder.order_id);

      const response = await apiRequest(
        `/api/cart/orders/${encodeURIComponent(targetOrder.order_id)}`,
        {
          method: "DELETE",
        }
      );

      const data =
        await response.json().catch(() => ({}));

      if (!response.ok) {
        const detail =
          typeof data?.detail === "string"
            ? data.detail
            : data?.detail?.message;
        throw new Error(
          detail || "I couldn't cancel the order. Please try again.",
        );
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

      const cancelledOrder = {
        ...targetOrder,
        status: data.status,
        timeline: Array.isArray(data.timeline)
          ? data.timeline
          : [
              ...(Array.isArray(targetOrder.timeline) ? targetOrder.timeline : []),
              { status: data.status, at: new Date().toISOString() },
            ],
      };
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
      pageContent = <HomePage restaurant={restaurant} restaurantMetadata={restaurantMetadata} menu={menu} loading={loadingMenu} error={menuError} searchQuery={searchQuery} setSearchQuery={setSearchQuery} categories={categories} selectedCategory={selectedCategory} onCategory={setSelectedCategory} navigate={navigate} onDetails={openItemDetails} onAdd={handleMenuAdd} cartUpdating={cartUpdating} discoveryRestaurants={restaurants} topRatedRestaurants={topRatedRestaurants} groceryListings={homeGroceryListings} groceryProducts={homeGroceryProducts} discoveryFacets={restaurantFacets} discoveryLoading={restaurantsLoading} discoveryError={restaurantsError} onDiscoveryRetry={() => setRestaurantsReloadKey((value) => value + 1)} activeSubdomain={activeRestaurantSubdomain || getSavedRestaurantSubdomain()} deliveryAddress={deliveryAddressPreview} menuApiBase={MENU_API} onCuisineSelect={(cuisine) => { setRestaurantRequest({ q: "", city: "", cuisine, locality: "", delivery: "all", diet: "all", menu_price: "all", min_rating: "", sort: "name", offset: 0 }); navigate("/restaurants"); }} />;
      break;
    case "menu":
      pageContent = <MenuPage restaurant={restaurant} restaurantMetadata={restaurantMetadata} items={sortedMenu} loading={loadingMenu} error={menuError} searchQuery={searchQuery} setSearchQuery={setSearchQuery} categories={categories} selectedCategory={selectedCategory} onCategory={setSelectedCategory} onDetails={openItemDetails} onAdd={handleMenuAdd} onRetry={() => loadMenu(getSavedRestaurantSubdomain())} sortOrder={sortOrder} setSortOrder={setSortOrder} cartUpdating={cartUpdating} navigate={navigate} />;
      break;
    case "restaurants":
      pageContent = <RestaurantsPage restaurants={restaurants} total={restaurantsTotal} offset={restaurantRequest.offset} facets={restaurantFacets} loading={restaurantsLoading} error={restaurantsError} navigate={navigate} onParamsChange={updateRestaurantRequest} initialRequest={restaurantRequest} onRetry={() => setRestaurantsReloadKey((value) => value + 1)} favoriteSubdomains={favorites.map((favorite) => favorite.subdomain)} onToggleFavorite={toggleFavorite} favoritePending={favoritePending} favoriteLoading={favoritesLoading} />;
      break;
    case "favorites":
      pageContent = <SavedRestaurantsPage favorites={favorites} loading={favoritesLoading} error={favoritesError} onRetry={() => { setFavoritesLoading(true); setFavoritesReloadKey((value) => value + 1); }} onRemove={toggleFavorite} favoritePending={favoritePending} navigate={navigate} />;
      break;
    case "restaurant-detail":
      pageContent = <RestaurantDetailsPage restaurant={restaurant} restaurantMetadata={restaurantMetadata} subdomain={route.subdomain} items={sortedMenu} loading={loadingMenu} error={menuError} searchQuery={searchQuery} setSearchQuery={setSearchQuery} categories={categories} selectedCategory={selectedCategory} onCategory={setSelectedCategory} onDetails={openItemDetails} onAdd={handleMenuAdd} onRetry={() => loadMenu(route.subdomain, true)} sortOrder={sortOrder} setSortOrder={setSortOrder} navigate={navigate} cartUpdating={cartUpdating} isFavorite={favorites.some((favorite) => favorite.subdomain === route.subdomain)} onToggleFavorite={() => void toggleFavorite(route.subdomain)} favoritePending={favoritePending === route.subdomain} favoriteLoading={favoritesLoading} />;
      break;
    case "dish":
      pageContent = loadingMenu ? <AppLoadingState text="Loading dish details..." /> : <DishDetailsPage item={activeDish} selectedVariation={activeDishVariation} setSelectedVariation={(variation) => { setSelectedVariation(variation); setSelectedVariationItemId(activeDish?.id); }} quantity={variationQuantity} setQuantity={setVariationQuantity} onAdd={addFromDetails} navigate={navigate} adding={cartUpdating} remainingQuantity={activeDishRemainingQuantity} />;
      break;
    case "cart":
      pageContent = <CartPage cart={cartForActiveRestaurant} cartCount={cartItemCount} menu={menu} subtotal={subtotal} updating={cartUpdating} loading={cartLoading} loadError={cartLoadError} onRetry={() => void syncCartFromAI(sessionId, activeRestaurantContext?.name, activeRestaurantContext?.subdomain)} onAdd={addToCart} onDecrease={decreaseQuantity} onRemove={removeFromCart} onClear={clearCart} navigate={navigate} couponCode={appliedCoupon} couponPreview={couponPreview} couponError={couponError} onApplyCoupon={applyCoupon} onRemoveCoupon={removeCoupon} />;
      break;
    case "checkout":
      pageContent = <CheckoutPage cart={cartForActiveRestaurant} subtotal={subtotal} placing={placingOrder} cartUpdating={cartUpdating} cartLoading={cartLoading} error={checkoutError} onPlaceOrder={placeOrder} navigate={navigate} storageKey={`food_agent_delivery_address:${sessionId}`} couponCode={appliedCoupon} couponPreview={couponPreview} couponError={couponError} onApplyCoupon={applyCoupon} onRemoveCoupon={removeCoupon} loyaltyPoints={appliedLoyaltyPoints} loyaltyError={loyaltyError} onApplyLoyaltyPoints={applyLoyaltyPoints} onRemoveLoyaltyPoints={removeLoyaltyPoints} />;
      break;
    case "orders":
      pageContent = <OrdersPage navigate={navigate} onReorder={(orderId) => { void reorderFromHistory(orderId); }} onCancel={cancelOrder} cancellingId={cancellingOrderId} reorderingId={reorderingOrderId} actionError={orderActionError} />;
      break;
    case "order-detail":
      pageContent = <OrderConfirmationPage order={detailOrder} loading={detailOrderLoading} error={detailOrderError} navigate={navigate} onCancel={cancelOrder} cancelling={cancellingOrderId === route.orderId} actionError={orderActionError} deliveryTracking={deliveryTracking} trackingLoading={trackingLoading} trackingError={trackingError} onRefreshTracking={refreshDeliveryTracking} onOrderRefresh={refreshOrderDetail} payment={paymentDetails} paymentLoading={paymentBusy} paymentError={paymentMessage} onStartPayment={() => startOrderPayment(route.orderId)} onTestPayment={(success) => completeSandboxPayment(route.orderId, success)} />;
      break;
    case "assistant":
      pageContent = <AssistantPage restaurant={restaurant} restaurantMetadata={restaurantMetadata} messages={messages} input={input} setInput={setInput} sending={sending} onSend={sendMessage} deliveryAddressRequest={deliveryAddressRequest} deliveryAddressDraft={deliveryAddressDraft} deliveryAddressError={deliveryAddressError} onSaveDeliveryAddress={saveChatDeliveryAddress} deliveryOrderReview={deliveryOrderReview} onEditDeliveryAddress={() => { setDeliveryAddressRequest({ missing_fields: [] }); setDeliveryAddressDraft(deliveryOrderReview?.delivery_address || {}); setDeliveryOrderReview(null); }} onConfirmDeliveryOrder={() => void sendMessage(null, "yes")} onCancelCheckout={() => void cancelChatCheckout()} />;
      break;
    case "profile":
      pageContent = <ProfilePage user={authenticatedUser} onSignOut={onSignOut} />;
      break;
    case "notifications":
      pageContent = <CustomerNotificationsPage navigate={navigate} onUnreadChange={setNotificationUnread} />;
      break;
    case "support":
      pageContent = <CustomerSupportPage navigate={navigate} />;
      break;
    case "restaurant-operations":
      pageContent = <RestaurantOperationsPage user={authenticatedUser} />;
      break;
    case "delivery-operations":
      pageContent = <DeliveryOperationsPage />;
      break;
    case "campaign-admin":
      pageContent = <CampaignAdminPage />;
      break;
    case "admin-operations":
      pageContent = <AdministratorOperationsPage />;
      break;
    case "delivery-zone-admin":
      pageContent = <DeliveryZoneAdminPage />;
      break;
    case "financial-admin":
      pageContent = <FinancialAdminPage />;
      break;
    case "partner-financials":
      pageContent = <PartnerFinancialsPage />;
      break;
    case "restaurant-management":
      pageContent = <RestaurantManagementPage />;
      break;
    default:
      pageContent = <section className="not-found-page"><h1>We couldn’t find that page.</h1><p>Choose a destination to keep exploring FoodAI.</p><button type="button" className="primary-action" onClick={() => navigate("/")}>Go home <ArrowRight size={15} /></button></section>;
  }

  return (
    <div className="app" id="top">
      <GlobalNavigation path={path} navigate={navigate} restaurant={restaurant} cartCount={cartItemCount} notificationUnread={notificationUnread} user={authenticatedUser} onSignOut={onSignOut} />
      {favoritesError && <div className="cart-toast cart-toast--error" role="alert"><span>{favoritesError}</span><button type="button" className="cart-toast-dismiss" aria-label="Dismiss favorites message" onClick={() => setFavoritesError("")}>×</button></div>}
      {cartNotice && <div className={`cart-toast cart-toast--${cartNotice.kind}`} role={cartNotice.kind === "error" ? "alert" : "status"} aria-live={cartNotice.kind === "error" ? "assertive" : "polite"}><span>{cartNotice.message}</span>{cartNotice.canRefresh && <button type="button" className="cart-toast-action" onClick={async () => { const refreshed = await syncCartFromAI(sessionId, activeRestaurantContext?.name, activeRestaurantContext?.subdomain); if (refreshed) setCartNotice({ kind: "success", message: "Your saved cart is up to date." }); }}>Refresh cart</button>}<button type="button" className="cart-toast-dismiss" aria-label="Dismiss cart message" onClick={() => setCartNotice(null)}>×</button></div>}
      <main className="page-shell routed-page-shell"><div className="routed-page-content" key={path}>{pageContent}</div></main>
      <GlobalFooter navigate={navigate} />
    </div>
  );
}

export default App;
