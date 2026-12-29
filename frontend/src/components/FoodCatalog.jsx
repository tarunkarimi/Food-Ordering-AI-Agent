import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, Leaf, Loader2, Plus, Search, Utensils, X } from "lucide-react";
import { formatCurrency, getMenuItemCategory, isMenuItemAvailable } from "../utils/menu";

const FOOD_IMAGES_BY_ID = {
  "item-001": "/images/food/chicken-biryani.jpg",
  "item-002": "/images/food/paneer-butter-masala.jpg",
  "item-003": "/images/food/masala-dosa.jpg",
  "item-004": "/images/food/veg-fried-rice.jpg",
  "item-005": "/images/food/chicken-65.jpg",
  "manual-biryani": "/images/food/chicken-biryani.jpg",
  "manual-paneer": "/images/food/paneer-butter-masala.jpg",
  "manual-dosa": "/images/food/masala-dosa.jpg",
  "manual-milk": "/images/food/indian-meal.jpg",
  "manual-rice": "/images/food/veg-fried-rice.jpg",
  "manual-apples": "/images/food/indian-meal.jpg",
  "manual-oil": "/images/food/indian-meal.jpg",
};

const FOOD_IMAGE_TITLE_RULES = [
  { match: /biryani/i, url: "/images/food/chicken-biryani.jpg" },
  { match: /paneer|butter\s*masala/i, url: "/images/food/paneer-butter-masala.jpg" },
  { match: /dosa/i, url: "/images/food/masala-dosa.jpg" },
  { match: /fried\s*rice|\brice\b/i, url: "/images/food/veg-fried-rice.jpg" },
  { match: /chicken\s*65|65/i, url: "/images/food/chicken-65.jpg" },
];

const FOOD_IMAGE_FALLBACK = "/images/food/indian-meal.jpg";

function sanitizeImageCandidate(candidate) {
  if (typeof candidate !== "string" || !candidate.trim()) return "";
  const value = candidate.trim();
  if (value.startsWith("/") && !value.startsWith("//")) return value;
  try {
    const url = new URL(value, window.location.origin);
    const sameOrigin = url.origin === window.location.origin;
    if ((url.protocol === "https:" || sameOrigin) && !url.username && !url.password) {
      return url.href;
    }
  } catch {
    // Ignore invalid image URLs.
  }
  return "";
}

function resolveCatalogImage(item) {
  const itemId = String(item?.id || item?.item_id || "");
  if (FOOD_IMAGES_BY_ID[itemId]) return FOOD_IMAGES_BY_ID[itemId];
  const title = String(item?.title || item?.name || "");
  for (const rule of FOOD_IMAGE_TITLE_RULES) {
    if (rule.match.test(title) || rule.match.test(itemId)) return rule.url;
  }
  return FOOD_IMAGE_FALLBACK;
}

function getMenuImageSource(item) {
  const image = item?.image;
  const candidate = item?.image_url || item?.imageUrl || item?.photo_url || item?.thumbnail_url ||
    (typeof image === "string" ? image : image?.url);
  return sanitizeImageCandidate(candidate) || resolveCatalogImage(item);
}

export function FoodImage({ item, variant = "card" }) {
  const source = getMenuImageSource(item);
  const [failedSource, setFailedSource] = useState(null);
  const unavailable = !source || failedSource === source;
  return (
    <div className={`food-photo food-photo--${variant}${unavailable ? " food-photo--unavailable" : ""}`}>
      {unavailable ? <span className="food-photo-unavailable-label" role="img" aria-label={`${item?.title || "Dish"} photo unavailable`}>Photo unavailable</span> : <img
        key={source}
        src={source}
        alt={item?.title ? `${item.title} prepared dish` : "Prepared Indian meal"}
        loading={variant === "detail" ? "eager" : "lazy"}
        decoding="async"
        onError={() => setFailedSource(source)}
      />}
    </div>
  );
}

export function SearchBar({
  value,
  onChange,
  onSubmit,
  placeholder = "Search dishes or ingredients",
  label = "Search menu",
  inputId = "catalog-search",
  onFocus,
  onBlur,
  autoComplete = "off",
}) {
  return (
    <form className="catalog-search" role="search" onSubmit={(event) => { event.preventDefault(); onSubmit?.(); }}>
      <Search size={18} aria-hidden="true" />
      <label className="visually-hidden" htmlFor={inputId}>{label}</label>
      {/* type=search keeps mobile search keyboards; native clear is suppressed in CSS so only the React clear control remains. */}
      <input
        id={inputId}
        type="search"
        enterKeyHint="search"
        autoComplete={autoComplete}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onFocus={onFocus}
        onBlur={onBlur}
        placeholder={placeholder}
      />
      {value ? (
        <button
          type="button"
          className="search-clear"
          aria-label="Clear search"
          onClick={() => onChange("")}
        >
          <X size={15} aria-hidden="true" />
        </button>
      ) : null}
    </form>
  );
}

export function CategoryNavigation({
  categories,
  selected,
  onSelect,
  allLabel = "All",
  ariaLabel = "Filter by category",
}) {
  if (categories.length < 2) return null;
  return (
    <div className="category-list" role="group" aria-label={ariaLabel}>
      {categories.map((category) => {
        const label = category === "All" ? allLabel : category;
        return (
          <button
            key={category}
            type="button"
            className={`category-chip${selected === category ? " is-selected" : ""}`}
            aria-pressed={selected === category}
            onClick={() => onSelect(category)}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}

export function FoodCard({ item, onDetails, onAdd, animationIndex = 0, addPending = false }) {
  const [added, setAdded] = useState(false);
  const [revealed, setRevealed] = useState(() => {
    if (typeof window === "undefined" || !("IntersectionObserver" in window)) return true;
    return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  });
  const cardRef = useRef(null);
  const available = isMenuItemAvailable(item);
  const vegetarian = item.is_vegetarian === true || item.is_veg === true || item.vegetarian === true;
  const dietKnown = vegetarian || item.is_vegetarian === false || item.is_veg === false || item.vegetarian === false;
  const visibleTags = (Array.isArray(item.tags) ? item.tags : []).filter((tag) => ["POPULAR", "BESTSELLER", "CHEF'S SPECIAL", "NEW"].includes(String(tag).toUpperCase())).slice(0, 1);
  const category = getMenuItemCategory(item);
  const variations = Array.isArray(item.variations) ? item.variations : [];
  const price = variations.length ? variations[0]?.price ?? item.base_price : item.base_price;

  useEffect(() => {
    const card = cardRef.current;
    if (!card || revealed) return undefined;
    const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (motionPreference.matches || !("IntersectionObserver" in window)) {
      setRevealed(true);
      return undefined;
    }
    const reveal = () => setRevealed(true);
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      reveal();
      observer.disconnect();
    }, { threshold: 0.01, rootMargin: "48px 0px 48px 0px" });
    const revealForReducedMotion = (event) => {
      if (!event.matches) return;
      reveal();
      observer.disconnect();
    };
    motionPreference.addEventListener?.("change", revealForReducedMotion);
    observer.observe(card);
    // Never leave menu cards permanently hidden if the observer misses.
    const fallback = window.setTimeout(reveal, 750);
    return () => {
      window.clearTimeout(fallback);
      observer.disconnect();
      motionPreference.removeEventListener?.("change", revealForReducedMotion);
    };
  }, [item.id, revealed]);

  return (
    <article ref={cardRef} className={`food-card${revealed ? " is-revealed" : ""}`} key={item.id} style={{ "--card-delay": `${Math.min(animationIndex * 65, 325)}ms` }}>
      <div className="food-card-media">
        <FoodImage item={item} />
        <div className="food-card-badges">
          {category && <span className="food-category">{category}</span>}
          {dietKnown && <span className={`diet-badge${vegetarian ? "" : " is-non-veg"}`}>{vegetarian && <Leaf size={12} />}{vegetarian ? "Vegetarian" : "Non-veg"}</span>}
          {visibleTags.map((tag) => <span className="menu-tag-badge" key={tag}>{String(tag).toUpperCase()}</span>)}
          {!available && <span className="unavailable-badge">Unavailable</span>}
        </div>
        <button type="button" className="photo-detail-button" onClick={() => onDetails(item)} aria-label={`View details for ${item.title}`} disabled={!available}>View details</button>
      </div>
      <div className="food-info">
        <div className="food-title-row">
          <h3><button type="button" className="food-title-button" onClick={() => onDetails(item)}>{item.title}</button></h3>
          {item.is_spicy === true && <span className="spice-mark" aria-label="Spicy">Spicy</span>}
        </div>
        <p className="food-description">{item.description || "Details and ingredients are available from the restaurant."}</p>
        <div className="food-bottom">
          <div className="food-price"><span>{variations.length ? "From" : "Price"}</span><strong>{formatCurrency(price)}</strong></div>
          <button className={`add-button${added ? " is-added" : ""}`} type="button" onClick={async () => {
            const result = await onAdd(item);
            if (!result) return;
            setAdded(true);
            window.setTimeout(() => setAdded(false), 900);
          }} disabled={!available || addPending} aria-label={available ? (addPending ? "Adding to cart" : added ? "Added to cart" : "Add") : `${item.title} unavailable`} aria-busy={addPending || undefined}>{added ? <Check size={16} /> : addPending ? <Loader2 className="spin" size={16} /> : <Plus size={16} />}<span>{added ? "Added" : addPending ? "Adding" : "Add"}</span></button>
        </div>
      </div>
    </article>
  );
}

export function EmptyState({ title, children, action, actionLabel = "Explore the menu" }) {
  return (
    <section className="page-empty-state">
      <span className="empty-cart-mark"><Utensils size={21} /></span>
      <h2>{title}</h2>
      <p>{children}</p>
      {action && <button className="text-action" type="button" onClick={action}>{actionLabel} <ArrowRight size={14} /></button>}
    </section>
  );
}
