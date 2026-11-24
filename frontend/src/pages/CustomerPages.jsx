import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Bot,
  CheckCircle2,
  ChevronRight,
  Clock3,
  CreditCard,
  Loader2,
  MapPin,
  Minus,
  Plus,
  Send,
  ShoppingCart,
  Trash2,
  UserRound,
} from "lucide-react";
import { apiRequest } from "../auth/auth";
import OrderingIntelligencePanel from "../components/OrderingIntelligencePanel";
import RevealOnScroll from "../components/RevealOnScroll";
import {
  CategoryNavigation,
  EmptyState,
  FoodCard,
  FoodImage,
  SearchBar,
} from "../components/FoodCatalog";
import { formatCurrency, getMenuItemCategory, isMenuItemAvailable } from "../utils/menu";

function PageHeading({ kicker, title, children }) {
  return <div className="page-heading"><p className="eyebrow">{kicker}</p><h1>{title}</h1>{children && <p>{children}</p>}</div>;
}

export function HomePage({ restaurant, menu, loading, error, searchQuery, setSearchQuery, categories, selectedCategory, onCategory, navigate, onDetails, onAdd }) {
  const featured = menu.filter(isMenuItemAvailable).slice(0, 4);
  const motionDishes = useMemo(() => menu.filter(isMenuItemAvailable).slice(0, 5), [menu]);
  const heroStageRef = useRef(null);
  const editorialRef = useRef(null);

  useEffect(() => {
    const stage = heroStageRef.current;
    if (!stage) return undefined;
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    const updateProgress = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (media.matches) {
          stage.style.setProperty("--hero-progress", "0");
          return;
        }
        const hero = stage.querySelector(".home-hero");
        if (!hero) return;
        const headerHeight = document.querySelector(".site-header")?.getBoundingClientRect().height || 0;
        const travel = Math.max(stage.offsetHeight - hero.offsetHeight, 1);
        const progress = Math.min(1, Math.max(0, (headerHeight - stage.getBoundingClientRect().top) / travel));
        stage.style.setProperty("--hero-progress", progress.toFixed(3));
      });
    };
    updateProgress();
    window.addEventListener("scroll", updateProgress, { passive: true });
    window.addEventListener("resize", updateProgress, { passive: true });
    media.addEventListener?.("change", updateProgress);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", updateProgress);
      window.removeEventListener("resize", updateProgress);
      media.removeEventListener?.("change", updateProgress);
    };
  }, []);

  useEffect(() => {
    const section = editorialRef.current;
    if (!section) return undefined;
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const tiles = [...section.querySelectorAll(".food-motion-image")];
    const stage = section.querySelector(".food-motion-stage");
    let frame = 0;
    const updateProgress = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const reducedMotion = media.matches;
        const headerHeight = document.querySelector(".site-header")?.getBoundingClientRect().height || 0;
        const range = Math.max(window.innerHeight - headerHeight, 1);
        const progress = reducedMotion ? 0 : Math.min(1, Math.max(0, (window.innerHeight - section.getBoundingClientRect().top) / range));
        section.style.setProperty("--editorial-progress", progress.toFixed(3));
        const middle = (tiles.length - 1) / 2;
        const startY = [-0.2, 0.17, -0.11, 0.16, -0.19];
        const endY = [-0.1, 0.08, -0.04, 0.08, -0.1];
        const startRotation = [-12, 8, -4, 9, -11];
        const endRotation = [-5, 4, -2, 4, -5];
        const startScale = [0.76, 0.88, 0.96, 0.88, 0.76];
        const endScale = [0.88, 0.94, 1, 0.94, 0.88];
        const stageWidth = stage?.clientWidth || window.innerWidth;
        const stageHeight = stage?.clientHeight || window.innerHeight;
        const tileWidth = tiles[0]?.offsetWidth || 180;
        const maxSpacing = Math.max(0, (stageWidth - tileWidth) / Math.max(tiles.length - 1, 1));
        const startSpacing = maxSpacing;
        const endSpacing = maxSpacing * 0.96;
        tiles.forEach((tile, index) => {
          const offset = index - middle;
          const x = offset * (startSpacing * (1 - progress) + endSpacing * progress);
          const y = stageHeight * (startY[index] * (1 - progress) + endY[index] * progress);
          const rotation = startRotation[index] * (1 - progress) + endRotation[index] * progress;
          const scale = startScale[index] * (1 - progress) + endScale[index] * progress;
          tile.style.setProperty("--motion-x", `${x.toFixed(1)}px`);
          tile.style.setProperty("--motion-y", `${y.toFixed(1)}px`);
          tile.style.setProperty("--motion-rotation", `${rotation.toFixed(2)}deg`);
          tile.style.setProperty("--motion-scale", scale.toFixed(3));
        });
      });
    };
    updateProgress();
    window.addEventListener("scroll", updateProgress, { passive: true });
    window.addEventListener("resize", updateProgress, { passive: true });
    media.addEventListener?.("change", updateProgress);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", updateProgress);
      window.removeEventListener("resize", updateProgress);
      media.removeEventListener?.("change", updateProgress);
    };
  }, [motionDishes]);

  return (
    <div className="home-experience">
      <div className="home-hero-stage" ref={heroStageRef} data-testid="home-hero-stage">
      <section className="home-hero" aria-label="FoodAI welcome">
        <div className="home-hero-copy">
          <p className="hero-kicker"><span className="hero-kicker-dot" /> GOOD FOOD, MADE SIMPLE</p>
          <h1>Good food.<br /><em>Good mood.</em></h1>
          <p>Find your next favourite from {restaurant} — with a little help from FoodAI.</p>
          <SearchBar value={searchQuery} onChange={setSearchQuery} onSubmit={() => navigate("/menu")} placeholder="Search dishes or ingredients" />
          <div className="home-hero-actions"><button className="primary-action" type="button" onClick={() => navigate("/menu")}>Explore menu <ArrowRight size={16} /></button><button className="secondary-action" type="button" onClick={() => navigate("/assistant")}>Ask FoodAI</button></div>
          <div className="home-location"><MapPin size={15} /><span>Ordering from {restaurant}</span></div>
        </div>
        <div className="home-hero-image" role="img" aria-label="Locally photographed Indian food">
          <div className="hero-photo-collage" aria-hidden="true">
            {[
              "/images/food/chicken-biryani.jpg",
              "/images/food/paneer-butter-masala.jpg",
              "/images/food/masala-dosa.jpg",
              "/images/food/veg-fried-rice.jpg",
              "/images/food/chicken-65.jpg",
            ].map((src, index) => <span className={`hero-photo-tile hero-photo-tile--${index + 1}`} key={src}><img src={src} alt="" loading="eager" decoding="async" /></span>)}
          </div>
          <span className="hero-orbit hero-orbit--one" aria-hidden="true" />
          <span className="hero-orbit hero-orbit--two" aria-hidden="true" />
        </div>
        <a className="hero-scroll-cue" href="#home-discover"><span>SCROLL TO DISCOVER</span><i aria-hidden="true" /></a>
      </section>
      </div>

      <section className="home-editorial" id="home-discover" aria-labelledby="home-editorial-title" ref={editorialRef} data-testid="food-motion-section">
        <div className="editorial-heading">
          <div className="editorial-overline">THE MENU, IN ITS OWN RHYTHM</div>
        <h2 id="home-editorial-title">Good things<br /><em>come around.</em></h2>
        <p>Explore what’s being served at {restaurant}. Find something familiar, or follow a new craving.</p>
        </div>
        <div className="food-motion-stage" aria-label="Food photographs from the menu" data-testid="food-motion-stage">
          {motionDishes.map((item, index) => <div className={"food-motion-image food-motion-image--" + (index + 1)} key={item.id} data-dish-id={item.id}>
            <FoodImage item={item} variant="editorial" />
          </div>)}
        </div>
        <button className="editorial-link" type="button" onClick={() => navigate("/menu")}>Explore the menu <ArrowRight size={16} /></button>
      </section>

      {categories.length > 1 && <RevealOnScroll>
        <section className="home-section category-section" aria-labelledby="home-categories-title">
          <div className="section-heading"><div><p className="eyebrow">EXPLORE BY CRAVING</p><h2 id="home-categories-title">What sounds <em>good?</em></h2></div></div>
          <CategoryNavigation categories={categories} selected={selectedCategory} onSelect={(category) => { onCategory(category); navigate("/menu"); }} />
        </section>
      </RevealOnScroll>}

      <RevealOnScroll>
        <section className="home-section" aria-labelledby="featured-title">
          <div className="section-heading"><div><p className="eyebrow">FROM THIS MENU</p><h2 id="featured-title">A few dishes to <em>discover.</em></h2></div></div>
          {error ? <div className="menu-state menu-state--error" role="alert">{error}</div> : loading ? <div className="menu-state" role="status"><Loader2 className="spin" size={20} />Loading dishes...</div> : featured.length ? <div className="menu-grid home-featured-grid">{featured.map((item, index) => <FoodCard key={item.id} animationIndex={index} item={item} onDetails={onDetails} onAdd={onAdd} />)}</div> : <EmptyState title="The menu is being prepared">Please check again in a little while.</EmptyState>}
        </section>
      </RevealOnScroll>

      <RevealOnScroll><section className="home-ai-callout"><span className="ai-avatar"><Bot size={20} /></span><div><p className="eyebrow">A LITTLE HELP, WHEN YOU WANT IT</p><h2>Not sure what to choose?</h2><p>Tell FoodAI what you feel like eating and get help from the real menu.</p></div><button className="primary-action" type="button" onClick={() => navigate("/assistant")}>Talk to FoodAI <ArrowRight size={16} /></button></section></RevealOnScroll>
      <RevealOnScroll className="home-story-reveal"><section className="home-product-story" aria-labelledby="home-story-title">
        <div className="home-product-story-inner"><p className="story-overline">A MORE THOUGHTFUL WAY TO ORDER</p><h2 id="home-story-title">Made for the<br /><em>way you eat.</em></h2><p>Explore the restaurant’s current menu, ask FoodAI for help, and keep track of the orders you choose to place.</p><div className="story-capabilities"><span><i>01</i> The real menu</span><span><i>02</i> FoodAI guidance</span><span><i>03</i> Your order history</span></div><button className="story-cta" type="button" onClick={() => navigate("/assistant")}>Find your next meal <ArrowRight size={16} /></button></div>
        <div className="story-orbit" aria-hidden="true"><span /><span /><span /><b>Food<br />AI</b></div>
      </section></RevealOnScroll>
      <RevealOnScroll className="home-insights"><OrderingIntelligencePanel restaurantName={restaurant} subdomain={import.meta.env.VITE_RESTAURANT_SUBDOMAIN || "test"} /></RevealOnScroll>
    </div>
  );
}

export function MenuPage({ restaurant, items, loading, error, searchQuery, setSearchQuery, categories, selectedCategory, onCategory, onDetails, onAdd, onRetry, sortOrder, setSortOrder }) {
  const [dietFilter, setDietFilter] = useState("all");
  const filteredItems = items.filter((item) => dietFilter === "all" || (dietFilter === "vegetarian" ? item.is_vegetarian === true : item.is_vegetarian === false));
  const groupedItems = categories.filter((category) => category !== "All").map((category) => ({
    category,
    items: filteredItems.filter((item) => getMenuItemCategory(item) === category),
  })).filter((group) => group.items.length);
  const uncategorizedItems = filteredItems.filter((item) => !getMenuItemCategory(item));
  if (uncategorizedItems.length) groupedItems.push({ category: "From the menu", items: uncategorizedItems });
  return (
    <section className="catalog-page">
      <PageHeading kicker={restaurant.toUpperCase()} title="Explore the menu">Find something you’ll love, made by the restaurant.</PageHeading>
      <div className="catalog-toolbar"><SearchBar value={searchQuery} onChange={setSearchQuery} /><label className="sort-control"><span>Sort by</span><select value={sortOrder} onChange={(event) => setSortOrder(event.target.value)}><option value="recommended">Recommended</option><option value="price-low">Price: low to high</option><option value="price-high">Price: high to low</option><option value="name">Name</option></select></label></div>
      <CategoryNavigation categories={categories} selected={selectedCategory} onSelect={onCategory} />
      <div className="catalog-diet-filters" role="group" aria-label="Filter by diet">
        {[['all', 'All dishes'], ['vegetarian', 'Vegetarian'], ['non-vegetarian', 'Non-vegetarian']].map(([value, label]) => <button key={value} type="button" aria-pressed={dietFilter === value} className={dietFilter === value ? "is-selected" : ""} onClick={() => setDietFilter(value)}>{label}</button>)}
      </div>
      <div className="catalog-result-label">{loading ? "Loading dishes" : `${filteredItems.length} ${filteredItems.length === 1 ? "dish" : "dishes"}`}</div>
      {error ? <div className="menu-state menu-state--error" role="alert"><span>{error}</span><button className="text-action" type="button" onClick={onRetry}>Try again <ArrowRight size={14} /></button></div> : loading ? <div className="menu-state" role="status"><Loader2 className="spin" size={20} />Setting the table...</div> : filteredItems.length ? groupedItems.map(({ category, items: group }) => <section className="menu-category-section" key={category} aria-labelledby={`menu-category-${category.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`}><header><h2 id={`menu-category-${category.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`}>{category}</h2><span>{group.length} {group.length === 1 ? "dish" : "dishes"}</span></header><div className="menu-grid catalog-grid">{group.map((item, index) => <FoodCard key={item.id} animationIndex={index} item={item} onDetails={onDetails} onAdd={onAdd} />)}</div></section>) : <EmptyState title="No dishes found">Try a different search, category, or dietary filter.</EmptyState>}
    </section>
  );
}

export function DishDetailsPage({ item, selectedVariation, setSelectedVariation, quantity, setQuantity, onAdd, navigate }) {
  if (!item) return <EmptyState title="Dish not found" action={() => navigate("/menu")}>This dish isn’t available in the current menu.</EmptyState>;
  const variations = Array.isArray(item.variations) ? item.variations : [];
  const available = isMenuItemAvailable(item);
  const price = selectedVariation?.price ?? item.base_price;
  return (
    <section className="dish-page">
      <button className="back-link" type="button" onClick={() => navigate("/menu")}><ArrowLeft size={15} /> Back to menu</button>
      <div className="dish-layout">
        <div className="dish-image"><FoodImage item={item} variant="detail" /></div>
        <div className="dish-content"><p className="eyebrow">{item.category || item.category_name || "FROM THE MENU"}</p><h1>{item.title}</h1><p className="dish-description">{item.description || "Details and ingredients are provided by the restaurant."}</p><strong className="dish-price">{formatCurrency(price)}</strong>
          {variations.length > 0 && <fieldset className="dish-options"><legend>Choose an option</legend>{variations.map((variation) => <label className={`dish-option${selectedVariation?.id === variation.id ? " is-selected" : ""}`} key={variation.id}><input type="radio" name="dish-variation" checked={selectedVariation?.id === variation.id} onChange={() => setSelectedVariation(variation)} /><span>{variation.name}</span><strong>{formatCurrency(variation.price)}</strong></label>)}</fieldset>}
          <div className="dish-purchase-row"><div className="dish-quantity"><span>Quantity</span><div><button type="button" aria-label="Decrease quantity" onClick={() => setQuantity((value) => Math.max(1, Number(value) - 1))}><Minus size={14} /></button><strong>{quantity}</strong><button type="button" aria-label="Increase quantity" onClick={() => setQuantity((value) => Math.min(99, Number(value) + 1))}><Plus size={14} /></button></div></div><button className="primary-action" type="button" onClick={() => onAdd(item, quantity)} disabled={!available || (variations.length > 0 && !selectedVariation)}><ShoppingCart size={16} /> Add to cart</button></div>
          {!available && <p className="availability-message">This item is currently unavailable.</p>}
        </div>
      </div>
    </section>
  );
}

export function CartPage({ cart, cartCount, menu, subtotal, updating, onAdd, onDecrease, onRemove, onClear, navigate }) {
  const [removingItemIds, setRemovingItemIds] = useState(() => new Set());
  async function removeLine(item) {
    setRemovingItemIds((current) => new Set(current).add(item.id));
    try {
      await onRemove(item);
    } finally {
      setRemovingItemIds((current) => {
        const next = new Set(current);
        next.delete(item.id);
        return next;
      });
    }
  }

  if (!cart.length) return <section className="cart-page"><PageHeading kicker="YOUR ORDER" title="Your cart" /><aside className="cart-empty-summary" role="complementary" aria-label="Cart summary"><span className="cart-count">{cartCount} items</span></aside><EmptyState title="Your cart is empty" action={() => navigate("/menu")}>Choose a dish from the menu to get started.</EmptyState></section>;
  return (
    <section className="cart-page"><PageHeading kicker="YOUR ORDER" title="Your cart">Review your dishes before checkout.</PageHeading><div className="cart-page-layout"><div className="cart-page-items">{cart.map((item) => { const menuItem = menu.find((entry) => String(entry.id) === String(item.item_id)) || item; const removing = removingItemIds.has(item.id); return <article className={`cart-page-item cart-item${removing ? " is-removing" : ""}`} aria-busy={removing || undefined} inert={removing} key={item.id}><FoodImage item={menuItem} variant="cart" /><div className="cart-page-item-info"><h2>{item.title}</h2>{item.variation?.name && item.variation.name !== "no_variant" && <span>{item.variation.name}</span>}<strong>{formatCurrency(item.base_price)} each</strong></div><div className="quantity-controls"><button type="button" disabled={updating} onClick={() => item.quantity <= 1 ? removeLine(item) : onDecrease(item)} aria-label={`Decrease quantity of ${item.title}`}><Minus size={13} /></button><span className="cart-quantity-value" key={item.quantity}>{item.quantity}</span><button type="button" disabled={updating} onClick={() => onAdd(item, 1)} aria-label={`Increase quantity of ${item.title}`}><Plus size={13} /></button><button type="button" className="delete-button" disabled={updating} onClick={() => void removeLine(item)} aria-label={`Remove ${item.title}`}><Trash2 size={14} /></button></div></article>; })}<button type="button" className="text-action cart-clear-link" onClick={onClear} disabled={updating}>Clear cart</button></div><aside className="cart-page-summary" role="complementary" aria-label="Cart summary"><div className="cart-page-count"><span>Items</span><strong key={cartCount}>{cartCount} items</strong></div><CartSummary subtotal={subtotal} navigate={navigate} /></aside></div></section>
  );
}

export function CartSummary({ subtotal, navigate, checkout = false, onCheckout, loading = false }) {
  return <aside className="cart-summary-card"><p className="eyebrow">ORDER SUMMARY</p><div className="cart-total"><span>Item subtotal</span><strong className="cart-subtotal-value" key={subtotal}>{formatCurrency(subtotal)}</strong></div><p className="cart-summary-note">This is the menu item subtotal. Any applicable charges and final total are confirmed by the restaurant.</p>{checkout ? <button className="checkout-button" type="button" onClick={onCheckout} disabled={loading}>{loading ? <><Loader2 className="spin" size={16} /> Placing order...</> : <>Place order <ArrowRight size={15} /></>}</button> : <button className="checkout-button" type="button" onClick={() => navigate("/checkout")}>Continue to checkout <ArrowRight size={15} /></button>}<button className="secondary-action cart-continue" type="button" onClick={() => navigate("/menu")}>Continue shopping</button></aside>;
}

export function CheckoutPage({ cart, subtotal, placing, error, onPlaceOrder, navigate }) {
  return <section className="checkout-page"><PageHeading kicker="CHECKOUT" title="Review your order">Your order will be sent to the restaurant for confirmation.</PageHeading>{error && <div className="page-error" role="alert">{error}</div>}{cart.length ? <div className="checkout-layout"><div className="checkout-review"><div className="checkout-info-card"><CreditCard size={18} /><div><strong>No online payment is collected here</strong><p>Payment and any additional charges are handled according to the restaurant’s checkout process.</p></div></div><h2>Order items</h2>{cart.map((item) => <div className="checkout-line" key={item.id}><span>{item.quantity} × {item.title}{item.variation?.name && item.variation.name !== "no_variant" ? ` · ${item.variation.name}` : ""}</span><strong>{formatCurrency(Number(item.base_price) * Number(item.quantity))}</strong></div>)}<button className="back-link" type="button" onClick={() => navigate("/cart")}><ArrowLeft size={15} /> Edit cart</button></div><CartSummary subtotal={subtotal} checkout onCheckout={onPlaceOrder} loading={placing} /></div> : <EmptyState title="Your cart is empty" action={() => navigate("/menu")}>Add a dish before continuing to checkout.</EmptyState>}</section>;
}

function orderItems(order) {
  if (!Array.isArray(order?.items)) return [];
  return order.items;
}

export function OrderStatus({ status }) {
  const normalized = String(status || "").toLowerCase();
  const cancelled = normalized === "cancelled" || normalized === "canceled";
  return <span className={`order-status-badge${cancelled ? " is-cancelled" : ""}`}><span />{status || "Status unavailable"}</span>;
}

export function OrderCard({ order, navigate, onReorder, onCancel, cancelling }) {
  return <article className="order-card"><div className="order-card-top"><div><p className="eyebrow">ORDER</p><button className="order-id-link" type="button" onClick={() => navigate(`/orders/${encodeURIComponent(order.order_id)}`)}>{order.order_id}<ChevronRight size={15} /></button></div><OrderStatus status={order.status} /></div><div className="order-card-items">{orderItems(order).slice(0, 3).map((item, index) => <span key={`${item.item_id || item.title || "item"}-${index}`}>{item.title || item.item_title || item.name || "Menu item"}{item.quantity ? ` × ${item.quantity}` : ""}</span>)}</div><div className="order-card-meta"><span><Clock3 size={13} />{order.created_at ? new Date(order.created_at).toLocaleString() : "Date unavailable"}</span><strong>{formatCurrency(order.subtotal)}</strong></div><div className="order-card-actions"><button className="secondary-action" type="button" onClick={() => navigate(`/orders/${encodeURIComponent(order.order_id)}`)}>View details</button><button className="text-action" type="button" onClick={() => onReorder(order.order_id)}>Reorder with FoodAI</button>{String(order.status).toLowerCase() === "confirmed" && <button className="cancel-order" type="button" disabled={cancelling} onClick={() => onCancel(order)}>{cancelling ? "Cancelling..." : "Cancel order"}</button>}</div></article>;
}

export function OrdersPage({ navigate, onReorder, onCancel, cancellingId, actionError = "" }) {
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function loadOrders(showLoading = false) {
    if (showLoading) {
      setLoading(true);
      setError("");
    }
    try {
      const response = await apiRequest("/api/orders?limit=50");
      const data = await response.json();
      if (!response.ok) throw new Error("Your order history is unavailable.");
      setOrders(Array.isArray(data) ? data : Array.isArray(data?.orders) ? data.orders : []);
    } catch (loadError) {
      setOrders([]);
      setError(loadError.message || "Your order history is unavailable.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    let active = true;
    apiRequest("/api/orders?limit=50")
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error("Your order history is unavailable.");
        if (active) setOrders(Array.isArray(data) ? data : Array.isArray(data?.orders) ? data.orders : []);
      })
      .catch((loadError) => {
        if (active) {
          setOrders([]);
          setError(loadError.message || "Your order history is unavailable.");
        }
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  async function cancelFromHistory(order) {
    const cancelled = await onCancel(order);
    if (cancelled) setOrders((current) => current.map((entry) => entry.order_id === order.order_id ? { ...entry, status: "cancelled" } : entry));
  }

  return <section className="orders-page"><PageHeading kicker="YOUR ACCOUNT" title="My orders">Your recent orders and their latest available status.</PageHeading>{actionError && <div className="page-error" role="alert">{actionError}</div>}{error && <div className="page-error" role="alert">{error}<button type="button" onClick={() => void loadOrders(true)}>Try again</button></div>}{loading ? <div className="menu-state" role="status"><Loader2 className="spin" size={20} />Loading your orders...</div> : orders.length ? <div className="orders-list">{orders.map((order) => <OrderCard key={order.order_id} order={order} navigate={navigate} onReorder={onReorder} onCancel={cancelFromHistory} cancelling={cancellingId === order.order_id} />)}</div> : !error && <EmptyState title="No orders yet" action={() => navigate("/menu")}>Your completed orders will appear here.</EmptyState>}</section>;
}

export function OrderConfirmationPage({ order, loading, error, navigate, onCancel, cancelling, actionError = "" }) {
  if (loading) return <div className="menu-state" role="status"><Loader2 className="spin" size={20} />Loading order details...</div>;
  if (error || !order) return <EmptyState title="Order details unavailable" action={() => navigate("/orders")}>{error || "We couldn’t find this order."}</EmptyState>;
  const cancelled = ["cancelled", "canceled"].includes(String(order.status).toLowerCase());
  const confirmed = String(order.status).toLowerCase() === "confirmed";
  return <section className="order-confirmation"><div className="confirmation-mark"><CheckCircle2 size={26} /></div><p className="eyebrow">ORDER DETAILS</p><h1>{cancelled ? "This order was cancelled." : confirmed ? "Thank you for your order." : "Order status"}</h1><p className="confirmation-copy">{cancelled ? "The restaurant confirmed cancellation of this order." : confirmed ? "This order is confirmed and saved in your order history." : "The restaurant has not confirmed this order status."}</p>{actionError && <div className="page-error" role="alert">{actionError}</div>}<article className="order-detail-card"><div className="order-card-top"><div><small>Order ID</small><strong>{order.order_id}</strong></div><OrderStatus status={order.status} /></div><div className="order-detail-meta"><span>{order.restaurant_name || "Restaurant"}</span><span>{order.created_at ? new Date(order.created_at).toLocaleString() : ""}</span></div>{orderItems(order).map((item, index) => <div className="checkout-line" key={`${item.item_id || item.title || "item"}-${index}`}><span>{item.quantity || 1} × {item.title || item.item_title || item.name || "Menu item"}</span><strong>{formatCurrency(Number(item.base_price || item.price || 0) * Number(item.quantity || 1))}</strong></div>)}<div className="cart-total detail-total"><span>Recorded subtotal</span><strong>{formatCurrency(order.subtotal)}</strong></div><p className="cart-summary-note">This recorded item subtotal is not a payment receipt or checkout total.</p>{confirmed && <button className="cancel-order" type="button" disabled={cancelling} onClick={() => onCancel(order)}>{cancelling ? "Cancelling..." : "Cancel order"}</button>}</article><div className="confirmation-actions"><button className="primary-action" type="button" onClick={() => navigate("/orders")}>View my orders <ArrowRight size={15} /></button><button className="secondary-action" type="button" onClick={() => navigate("/menu")}>Back to menu</button></div></section>;
}

export function AssistantPage({ restaurant, messages, input, setInput, sending, onSend }) {
  const messagesRef = useRef(null);

  useEffect(() => {
    const container = messagesRef.current;
    if (!container) return;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    container.scrollTo({
      top: container.scrollHeight,
      behavior: reducedMotion ? "auto" : "smooth",
    });
  }, [messages, sending]);

  return <section className="assistant-page"><PageHeading kicker={`FOODAI · ${restaurant.toUpperCase()}`} title="What sounds good?">Ask about dishes, ingredients, or ideas for your next meal.</PageHeading><div className="assistant-workspace"><div className="assistant-welcome"><span className="ai-avatar"><Bot size={21} /></span><h2>Your food assistant</h2><p>FoodAI can help you explore the restaurant’s menu using your conversation and preferences.</p><div className="assistant-prompts"><button type="button" onClick={() => onSend(null, "What do you recommend?")} disabled={sending}>What do you recommend?</button><button type="button" onClick={() => onSend(null, "I’m in the mood for something spicy.")} disabled={sending}>Something spicy</button><button type="button" onClick={() => onSend(null, "Show me vegetarian options.")} disabled={sending}>Vegetarian options</button></div></div><div className="assistant-conversation"><div ref={messagesRef} className="messages assistant-messages" aria-live="polite" aria-relevant="additions text">{messages.map((message, index) => <div key={index} className={`message ${message.role === "user" ? "user-message" : "ai-message"}`}>{message.role !== "user" && <span className="message-avatar"><Bot size={14} /></span>}<div className="message-bubble">{message.content}</div></div>)}{sending && <div className="message ai-message typing" role="status" aria-label="FoodAI is responding"><span className="message-avatar"><Bot size={14} /></span><div className="message-bubble typing-dots"><i /><i /><i /></div></div>}</div><form className="chat-input assistant-chat-input" onSubmit={onSend}><label className="visually-hidden" htmlFor="assistant-message">Message FoodAI</label><input id="assistant-message" value={input} onChange={(event) => setInput(event.target.value)} placeholder="Ask me what you’d like..." disabled={sending} /><button type="submit" disabled={!input.trim() || sending} aria-label="Send message">{sending ? <Loader2 className="spin" size={17} /> : <Send size={17} />}</button></form></div></div></section>;
}

export function ProfilePage({ user, onSignOut }) {
  const [preferences, setPreferences] = useState({});
  const [savedPreferences, setSavedPreferences] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [loadError, setLoadError] = useState('');
  const [loadAttempt, setLoadAttempt] = useState(0);

  const fields = [
    ['cuisine_preference', 'Cuisine preference', 'e.g. South Indian, Thai'],
    ['spice_level', 'Spice level', 'e.g. mild, medium, hot'],
    ['dietary_preference', 'Dietary preference', 'e.g. vegetarian, vegan'],
    ['meal_preference', 'Meal preference', 'e.g. lunch, dinner'],
    ['notes', 'Other notes', 'Anything else you would like FoodAI to remember'],
  ];

  useEffect(() => {
    let active = true;
    apiRequest('/api/preferences')
      .then(async (response) => {
        if (!response.ok) throw new Error('Saved preferences are unavailable.');
        const data = await response.json();
        if (active) {
          const current = data.preferences || {};
          setPreferences(current);
          setSavedPreferences(current);
        }
      })
      .catch((error) => {
        if (active) setLoadError(error.message || 'Your saved preferences could not be loaded.');
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [loadAttempt]);

  function retryLoadPreferences() {
    setLoading(true);
    setLoadError('');
    setLoadAttempt((attempt) => attempt + 1);
  }

  async function savePreferences(event) {
    event.preventDefault();
    setSaving(true);
    setMessage('');
    try {
      const payload = Object.fromEntries(fields
        .map(([key]) => [key, String(preferences?.[key] || '').trim()])
        .filter(([, value]) => value));
      const response = await apiRequest('/api/preferences', {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Preferences could not be saved.');
      const persisted = data.preferences || {};
      setPreferences(persisted);
      setSavedPreferences(persisted);
      setMessage('Your preferences were saved to your account.');
    } catch (error) {
      setMessage(error.message || 'Preferences could not be saved.');
    } finally {
      setSaving(false);
    }
  }

  const savedEntries = fields.filter(([key]) => String(savedPreferences?.[key] || '').trim());

  return (
    <section className="profile-page">
      <PageHeading kicker="YOUR ACCOUNT" title="Profile and preferences">Your account details and saved food preferences.</PageHeading>
      <div className="profile-layout">
        <article className="profile-card">
          <span className="profile-avatar"><UserRound size={24} /></span>
          <p className="eyebrow">ACCOUNT</p>
          <h2>{user?.name || user?.full_name || user?.email || user?.phone || 'FoodAI member'}</h2>
          {user?.email && <p>{user.email}</p>}
          {user?.phone && <p>{user.phone}</p>}
          <button className="cancel-order profile-signout" type="button" onClick={onSignOut}>Sign out</button>
        </article>
        <div className="preferences-column">
          <section className="preferences-card saved-preferences" aria-labelledby="saved-preferences-title" aria-live="polite">
            <p className="eyebrow">PERSONALIZATION</p>
            <h2 id="saved-preferences-title">Your saved food preferences</h2>
            {loading ? <div className="menu-state" role="status"><Loader2 className="spin" size={18} />Loading saved preferences...</div> : loadError ? (
              <div className="preference-load-error" role="alert">
                <p>{loadError}</p>
                <button className="secondary-action" type="button" onClick={retryLoadPreferences}>Try again</button>
              </div>
            ) : savedEntries.length ? (
              <dl className="saved-preference-list">
                {savedEntries.map(([key, label]) => <div className="saved-preference-row" key={key}><dt>{label}</dt><dd>{savedPreferences[key]}</dd></div>)}
              </dl>
            ) : <p className="preferences-empty">You have not saved any food preferences yet. Add a few below to personalize your experience.</p>}
          </section>
          <form className="preferences-card preferences-editor" onSubmit={savePreferences}>
            <p className="eyebrow">EDIT YOUR PROFILE</p>
            <h2>Edit preferences</h2>
            {loading ? <div className="menu-state" role="status"><Loader2 className="spin" size={18} />Preparing your preference form...</div> : fields.map(([key, label, placeholder]) => (
              <label className="preference-field" key={key}>
                <span>{label}</span>
                <input value={preferences?.[key] || ''} placeholder={placeholder} onChange={(event) => setPreferences((current) => ({ ...current, [key]: event.target.value }))} />
              </label>
            ))}
            {message && <p className={"profile-message" + (message.startsWith("Your preferences were saved") ? "" : " is-error")} role={message.startsWith("Your preferences were saved") ? "status" : "alert"} key={message}>{message}</p>}
            <button className="primary-action" type="submit" disabled={loading || saving || Boolean(loadError)}>{saving ? 'Saving...' : 'Save preferences'}</button>
          </form>
        </div>
      </div>
    </section>
  );
}
export function AppLoadingState({ text }) {
  return <div className="menu-state" role="status"><Loader2 className="spin" size={20} />{text}</div>;
}

