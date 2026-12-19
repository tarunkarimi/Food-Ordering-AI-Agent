import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, Leaf, Loader2, Plus, Search, Utensils, X } from "lucide-react";
import { formatCurrency, getMenuItemCategory, isMenuItemAvailable } from "../utils/menu";

const FOOD_IMAGES_BY_ID = {
  "item-001": "/images/food/chicken-biryani.jpg",
  "item-002": "/images/food/paneer-butter-masala.jpg",
  "item-003": "/images/food/masala-dosa.jpg",
  "item-004": "/images/food/veg-fried-rice.jpg",
  "item-005": "/images/food/chicken-65.jpg",
};

function getMenuImageSource(item) {
  const itemId = String(item?.id || "");
  const mappedImage = FOOD_IMAGES_BY_ID[itemId];
  const image = item?.image;
  const candidate = item?.image_url || item?.imageUrl || item?.photo_url || item?.thumbnail_url ||
    (typeof image === "string" ? image : image?.url);
  let verifiedCandidate = "";
  if (typeof candidate === "string" && candidate.trim()) {
    const value = candidate.trim();
    if (value.startsWith("/") && !value.startsWith("//")) {
      verifiedCandidate = value;
    } else {
      try {
        const url = new URL(value, window.location.origin);
        const sameOrigin = url.origin === window.location.origin;
        if ((url.protocol === "https:" || sameOrigin) && !url.username && !url.password) {
          verifiedCandidate = url.href;
        }
      } catch {
        // Ignore invalid image URLs and show the unavailable-image state.
      }
    }
  }
  return verifiedCandidate || mappedImage || "";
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

export function SearchBar({ value, onChange, onSubmit, placeholder = "Search dishes or ingredients", label = "Search menu" }) {
  return (
    <form className="catalog-search" onSubmit={(event) => { event.preventDefault(); onSubmit?.(); }}>
      <Search size={18} aria-hidden="true" />
      <label className="visually-hidden" htmlFor="catalog-search">{label}</label>
      <input id="catalog-search" type="search" value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} />
      {value && <button type="button" className="search-clear" aria-label="Clear search" onClick={() => onChange("")}><X size={15} /></button>}
    </form>
  );
}

export function CategoryNavigation({ categories, selected, onSelect }) {
  if (categories.length < 2) return null;
  return (
    <div className="category-list" role="group" aria-label="Filter by category">
      {categories.map((category) => (
        <button key={category} type="button" className={`category-chip${selected === category ? " is-selected" : ""}`} aria-pressed={selected === category} onClick={() => onSelect(category)}>{category}</button>
      ))}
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
    if (!card) return undefined;
    const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (motionPreference.matches || !("IntersectionObserver" in window)) return undefined;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      setRevealed(true);
      observer.disconnect();
    }, { threshold: 0.08, rootMargin: "0px 0px -4% 0px" });
    const revealForReducedMotion = (event) => {
      if (!event.matches) return;
      setRevealed(true);
      observer.disconnect();
    };
    motionPreference.addEventListener?.("change", revealForReducedMotion);
    observer.observe(card);
    return () => {
      observer.disconnect();
      motionPreference.removeEventListener?.("change", revealForReducedMotion);
    };
  }, [item.id]);

  return (
    <article ref={cardRef} className={`food-card${revealed ? " is-revealed" : ""}`} inert={!revealed} key={item.id} style={{ "--card-delay": `${Math.min(animationIndex * 65, 325)}ms` }}>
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
          <button className={`add-button${added ? " is-added" : ""}`} type="button" onClick={async () => { const result = await onAdd(item); if (result) setAdded(true); }} disabled={!available || added || addPending} aria-label={available ? (added ? "Added to cart" : addPending ? "Adding to cart" : "Add") : `${item.title} unavailable`} aria-busy={addPending || undefined}>{added ? <Check size={16} /> : addPending ? <Loader2 className="spin" size={16} /> : <Plus size={16} />}<span>{added ? "Added" : addPending ? "Adding" : "Add"}</span></button>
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
