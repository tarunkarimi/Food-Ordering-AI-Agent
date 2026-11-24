import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, Leaf, Plus, Search, Utensils, X } from "lucide-react";
import { formatCurrency, getMenuItemCategory, isMenuItemAvailable } from "../utils/menu";

const DEFAULT_FOOD_IMAGE = "/images/food/indian-meal.jpg";

const FOOD_IMAGES_BY_ID = {
  "item-001": "/images/food/chicken-biryani.jpg",
  "item-002": "/images/food/paneer-butter-masala.jpg",
  "item-003": "/images/food/masala-dosa.jpg",
  "item-004": "/images/food/veg-fried-rice.jpg",
  "item-005": "/images/food/chicken-65.jpg",
};

const FOOD_IMAGES_BY_TITLE = {
  "chicken biryani": "/images/food/chicken-biryani.jpg",
  "paneer butter masala": "/images/food/paneer-butter-masala.jpg",
  "masala dosa": "/images/food/masala-dosa.jpg",
  "veg fried rice": "/images/food/veg-fried-rice.jpg",
  "chicken 65": "/images/food/chicken-65.jpg",
};

const FOOD_IMAGES_BY_CATEGORY = {
  "soups": "/images/food/indian-meal.jpg",
  "vegetarian starters": "/images/food/paneer-butter-masala.jpg",
  "non vegetarian starters": "/images/food/chicken-65.jpg",
  "tandoor and grilled": "/images/food/chicken-65.jpg",
  "indian vegetarian mains": "/images/food/paneer-butter-masala.jpg",
  "indian non vegetarian mains": "/images/food/chicken-biryani.jpg",
  "dal and lentils": "/images/food/paneer-butter-masala.jpg",
  "biryani": "/images/food/chicken-biryani.jpg",
  "rice and pulao": "/images/food/veg-fried-rice.jpg",
  "chinese and indo chinese": "/images/food/veg-fried-rice.jpg",
  "breads and rotis": "/images/food/masala-dosa.jpg",
  "salads and accompaniments": "/images/food/indian-meal.jpg",
  "burgers sandwiches and wraps": "/images/food/indian-meal.jpg",
  "pizza and pasta": "/images/food/indian-meal.jpg",
  "breakfast": "/images/food/masala-dosa.jpg",
  "kids menu": "/images/food/masala-dosa.jpg",
  "desserts": "/images/food/indian-meal.jpg",
  "beverages": "/images/food/indian-meal.jpg",
};

function normalizeDishTitle(title) {
  return String(title || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
}

function getMenuImageSource(item) {
  const itemId = String(item?.id || "");
  const title = normalizeDishTitle(item?.title);
  const category = normalizeDishTitle(item?.category || item?.category_name || item?.menu_category);
  const mappedImage = FOOD_IMAGES_BY_ID[itemId] || FOOD_IMAGES_BY_TITLE[title];
  const image = item?.image;
  const candidate = item?.image_url || item?.imageUrl || item?.photo_url || item?.thumbnail_url ||
    (typeof image === "string" ? image : image?.url);
  const localCandidate = typeof candidate === "string" && candidate.trim().startsWith("/images/food/")
    ? candidate.trim()
    : "";
  return mappedImage || localCandidate || FOOD_IMAGES_BY_CATEGORY[category] || DEFAULT_FOOD_IMAGE;
}

export function FoodImage({ item, variant = "card" }) {
  const source = getMenuImageSource(item);
  return (
    <div className={`food-photo food-photo--${variant}`}>
      <img
        key={source}
        src={source}
        alt={item?.title ? `${item.title} prepared dish` : "Prepared Indian meal"}
        loading={variant === "detail" ? "eager" : "lazy"}
        decoding="async"
        onError={(event) => {
          const imageElement = event.currentTarget;
          if (imageElement.dataset.localFallbackApplied) return;
          imageElement.dataset.localFallbackApplied = "true";
          imageElement.src = DEFAULT_FOOD_IMAGE;
        }}
      />
    </div>
  );
}

export function SearchBar({ value, onChange, onSubmit, placeholder = "Search dishes or ingredients" }) {
  return (
    <form className="catalog-search" onSubmit={(event) => { event.preventDefault(); onSubmit?.(); }}>
      <Search size={18} aria-hidden="true" />
      <label className="visually-hidden" htmlFor="catalog-search">Search menu</label>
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

export function FoodCard({ item, onDetails, onAdd, animationIndex = 0 }) {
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
          <button className={`add-button${added ? " is-added" : ""}`} type="button" onClick={async () => { const result = await onAdd(item); if (result) setAdded(true); }} disabled={!available || added} aria-label={available ? (added ? "Added to cart" : "Add") : `${item.title} unavailable`}>{added ? <Check size={16} /> : <Plus size={16} />}<span>{added ? "Added" : "Add"}</span></button>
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
