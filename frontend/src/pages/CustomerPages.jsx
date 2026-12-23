import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Bot,
  CheckCircle2,
  ChevronRight,
  Clock3,
  CreditCard,
  Heart,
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
import {
  formatCurrency,
  getMenuItemCategory,
  isMenuItemAvailable,
} from "../utils/menu";

function PageHeading({ kicker, title, children }) {
  return (
    <div className="page-heading">
      <p className="eyebrow">{kicker}</p>
      <h1>{title}</h1>
      {children && <p>{children}</p>}
    </div>
  );
}

export function HomePage({
  restaurant,
  menu,
  loading,
  error,
  searchQuery,
  setSearchQuery,
  categories,
  selectedCategory,
  onCategory,
  navigate,
  onDetails,
  onAdd,
  cartUpdating = false,
  discoveryRestaurants = [],
  topRatedRestaurants = [],
  discoveryFacets = { cuisines: [] },
  discoveryLoading = false,
  discoveryError = "",
  onDiscoveryRetry,
  onCuisineSelect,
}) {
  const featured = menu.filter(isMenuItemAvailable).slice(0, 4);
  const ratedRestaurants = topRatedRestaurants
    .filter(
      (entry) =>
        entry.average_rating != null &&
        Number.isFinite(Number(entry.average_rating)),
    )
    .sort(
      (left, right) =>
        Number(right.average_rating) - Number(left.average_rating) ||
        left.name.localeCompare(right.name),
    )
    .slice(0, 3);
  const motionDishes = useMemo(
    () => menu.filter(isMenuItemAvailable).slice(0, 5),
    [menu],
  );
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
        const headerHeight =
          document.querySelector(".site-header")?.getBoundingClientRect()
            .height || 0;
        const travel = Math.max(stage.offsetHeight - hero.offsetHeight, 1);
        const progress = Math.min(
          1,
          Math.max(
            0,
            (headerHeight - stage.getBoundingClientRect().top) / travel,
          ),
        );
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
        const headerHeight =
          document.querySelector(".site-header")?.getBoundingClientRect()
            .height || 0;
        const range = Math.max(window.innerHeight - headerHeight, 1);
        const progress = reducedMotion
          ? 0
          : Math.min(
              1,
              Math.max(
                0,
                (window.innerHeight - section.getBoundingClientRect().top) /
                  range,
              ),
            );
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
        const maxSpacing = Math.max(
          0,
          (stageWidth - tileWidth) / Math.max(tiles.length - 1, 1),
        );
        const startSpacing = maxSpacing;
        const endSpacing = maxSpacing * 0.96;
        tiles.forEach((tile, index) => {
          const offset = index - middle;
          const x =
            offset * (startSpacing * (1 - progress) + endSpacing * progress);
          const y =
            stageHeight *
            (startY[index] * (1 - progress) + endY[index] * progress);
          const rotation =
            startRotation[index] * (1 - progress) +
            endRotation[index] * progress;
          const scale =
            startScale[index] * (1 - progress) + endScale[index] * progress;
          tile.style.setProperty("--motion-x", `${x.toFixed(1)}px`);
          tile.style.setProperty("--motion-y", `${y.toFixed(1)}px`);
          tile.style.setProperty(
            "--motion-rotation",
            `${rotation.toFixed(2)}deg`,
          );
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
      <div
        className="home-hero-stage"
        ref={heroStageRef}
        data-testid="home-hero-stage"
      >
        <section className="home-hero" aria-label="FoodAI welcome">
          <div className="home-hero-copy">
            <p className="hero-kicker">
              <span className="hero-kicker-dot" /> GOOD FOOD, MADE SIMPLE
            </p>
            <h1>
              Good food.
              <br />
              <em>Good mood.</em>
            </h1>
            <p>
              Find your next favourite from {restaurant} — with a little help
              from FoodAI.
            </p>
            <SearchBar
              value={searchQuery}
              onChange={setSearchQuery}
              onSubmit={() => navigate("/menu")}
              placeholder="Search dishes or ingredients"
            />
            <div className="home-hero-actions">
              <button
                className="primary-action"
                type="button"
                onClick={() => navigate("/menu")}
              >
                Explore menu <ArrowRight size={16} />
              </button>
              <button
                className="secondary-action"
                type="button"
                onClick={() => navigate("/assistant")}
              >
                Ask FoodAI
              </button>
            </div>
            <div className="home-location">
              <MapPin size={15} />
              <span>Ordering from {restaurant}</span>
            </div>
          </div>
          <div
            className="home-hero-image"
            role="img"
            aria-label="Locally photographed Indian food"
          >
            <div className="hero-photo-collage" aria-hidden="true">
              {[
                "/images/food/chicken-biryani.jpg",
                "/images/food/paneer-butter-masala.jpg",
                "/images/food/masala-dosa.jpg",
                "/images/food/veg-fried-rice.jpg",
                "/images/food/chicken-65.jpg",
              ].map((src, index) => (
                <span
                  className={`hero-photo-tile hero-photo-tile--${index + 1}`}
                  key={src}
                >
                  <img src={src} alt="" loading="eager" decoding="async" />
                </span>
              ))}
            </div>
            <span className="hero-orbit hero-orbit--one" aria-hidden="true" />
            <span className="hero-orbit hero-orbit--two" aria-hidden="true" />
          </div>
          <a className="hero-scroll-cue" href="#home-discover">
            <span>SCROLL TO DISCOVER</span>
            <i aria-hidden="true" />
          </a>
        </section>
      </div>

      <section
        className="home-editorial"
        id="home-discover"
        aria-labelledby="home-editorial-title"
        ref={editorialRef}
        data-testid="food-motion-section"
      >
        <div className="editorial-heading">
          <div className="editorial-overline">THE MENU, IN ITS OWN RHYTHM</div>
          <h2 id="home-editorial-title">
            Good things
            <br />
            <em>come around.</em>
          </h2>
          <p>
            Explore what’s being served at {restaurant}. Find something
            familiar, or follow a new craving.
          </p>
        </div>
        <div
          className="food-motion-stage"
          aria-label="Food photographs from the menu"
          data-testid="food-motion-stage"
        >
          {motionDishes.map((item, index) => (
            <div
              className={"food-motion-image food-motion-image--" + (index + 1)}
              key={item.id}
              data-dish-id={item.id}
            >
              <FoodImage item={item} variant="editorial" />
            </div>
          ))}
        </div>
        <button
          className="editorial-link"
          type="button"
          onClick={() => navigate("/menu")}
        >
          Explore the menu <ArrowRight size={16} />
        </button>
      </section>

      {categories.length > 1 && (
        <RevealOnScroll>
          <section
            className="home-section category-section"
            aria-labelledby="home-categories-title"
          >
            <div className="section-heading">
              <div>
                <p className="eyebrow">EXPLORE BY CRAVING</p>
                <h2 id="home-categories-title">
                  What sounds <em>good?</em>
                </h2>
              </div>
            </div>
            <CategoryNavigation
              categories={categories}
              selected={selectedCategory}
              onSelect={(category) => {
                onCategory(category);
                navigate("/menu");
              }}
            />
          </section>
        </RevealOnScroll>
      )}

      <RevealOnScroll>
        <section
          className="home-section home-restaurant-discovery"
          aria-labelledby="home-restaurants-title"
        >
          <div className="section-heading">
            <div>
              <p className="eyebrow">RESTAURANTS IN THE CATALOG</p>
              <h2 id="home-restaurants-title">
                Find your next <em>table.</em>
              </h2>
            </div>
            <button
              className="editorial-link"
              type="button"
              onClick={() => navigate("/restaurants")}
            >
              View all restaurants <ArrowRight size={16} />
            </button>
          </div>
          {discoveryError ? (
            <div className="menu-state menu-state--error" role="alert">
              <span>{discoveryError}</span>
              <button
                className="text-action"
                type="button"
                onClick={onDiscoveryRetry}
              >
                Try again <ArrowRight size={14} />
              </button>
            </div>
          ) : discoveryLoading ? (
            <div className="menu-state" role="status">
              <Loader2 className="spin" size={20} />
              Loading restaurant catalog...
            </div>
          ) : (
            <>
              {discoveryFacets.cuisines?.length > 0 && (
                <div
                  className="cuisine-collections"
                  aria-label="Browse restaurant cuisines"
                >
                  {discoveryFacets.cuisines.map((cuisine) => (
                    <button
                      key={cuisine.name}
                      type="button"
                      className="category-chip"
                      onClick={() => onCuisineSelect?.(cuisine.name)}
                    >
                      {cuisine.name}
                      <span>{cuisine.count}</span>
                    </button>
                  ))}
                </div>
              )}
              {ratedRestaurants.length > 0 && (
                <div className="restaurant-collection">
                  <h3>Highest rated listings</h3>
                  <div className="restaurant-grid">
                    {ratedRestaurants.map((entry) => (
                      <article
                        className="restaurant-card"
                        key={`rated-${entry.subdomain}`}
                      >
                        <p className="eyebrow">CATALOG RATING</p>
                        <h4>{entry.name}</h4>
                        <p>
                          {(entry.cuisine_types || []).join(" · ") ||
                            "Cuisine details unavailable"}
                        </p>
                        <p>
                          Rating {Number(entry.average_rating).toFixed(1)} / 5
                        </p>
                        <button
                          className="primary-action"
                          type="button"
                          onClick={() =>
                            navigate(
                              `/restaurants/${encodeURIComponent(entry.subdomain)}`,
                            )
                          }
                        >
                          View restaurant <ArrowRight size={15} />
                        </button>
                      </article>
                    ))}
                  </div>
                </div>
              )}
              {discoveryRestaurants.length > 0 ? (
                <div className="restaurant-collection">
                  <h3>Explore restaurants</h3>
                  <div className="restaurant-grid">
                    {discoveryRestaurants
                      .slice(0, ratedRestaurants.length ? 6 : 3)
                      .map((entry) => (
                        <article
                          className="restaurant-card"
                          key={entry.subdomain}
                        >
                          <p className="eyebrow">
                            {entry.listing_type === "demo"
                              ? "DEMO LISTING"
                              : "RESTAURANT"}
                          </p>
                          <h4>{entry.name}</h4>
                          <p>
                            {(entry.cuisine_types || []).join(" · ") ||
                              "Cuisine details unavailable"}
                          </p>
                          <p>
                            {[entry.locality, entry.city]
                              .filter(Boolean)
                              .join(" · ") || "Location data not available"}
                          </p>
                          {entry.delivery_available === true && (
                            <p>Delivery available</p>
                          )}
                          {entry.delivery_available === false && (
                            <p>Delivery unavailable</p>
                          )}
                          <button
                            className="primary-action"
                            type="button"
                            onClick={() =>
                              navigate(
                                `/restaurants/${encodeURIComponent(entry.subdomain)}`,
                              )
                            }
                          >
                            View restaurant <ArrowRight size={15} />
                          </button>
                        </article>
                      ))}
                  </div>
                </div>
              ) : (
                <EmptyState title="No restaurants are listed yet">
                  Restaurant listings will appear here when the catalog is
                  available.
                </EmptyState>
              )}
            </>
          )}
        </section>
      </RevealOnScroll>

      <RevealOnScroll>
        <section className="home-section" aria-labelledby="featured-title">
          <div className="section-heading">
            <div>
              <p className="eyebrow">FROM THIS MENU</p>
              <h2 id="featured-title">
                A few dishes to <em>discover.</em>
              </h2>
            </div>
          </div>
          {error ? (
            <div className="menu-state menu-state--error" role="alert">
              {error}
            </div>
          ) : loading ? (
            <div className="menu-state" role="status">
              <Loader2 className="spin" size={20} />
              Loading dishes...
            </div>
          ) : featured.length ? (
            <div className="menu-grid home-featured-grid">
              {featured.map((item, index) => (
                <FoodCard
                  key={item.id}
                  animationIndex={index}
                  item={item}
                  onDetails={onDetails}
                  onAdd={onAdd}
                  addPending={cartUpdating}
                />
              ))}
            </div>
          ) : (
            <EmptyState title="The menu is being prepared">
              Please check again in a little while.
            </EmptyState>
          )}
        </section>
      </RevealOnScroll>

      <RevealOnScroll>
        <section className="home-ai-callout">
          <span className="ai-avatar">
            <Bot size={20} />
          </span>
          <div>
            <p className="eyebrow">A LITTLE HELP, WHEN YOU WANT IT</p>
            <h2>Not sure what to choose?</h2>
            <p>
              Tell FoodAI what you feel like eating and get help from the real
              menu.
            </p>
          </div>
          <button
            className="primary-action"
            type="button"
            onClick={() => navigate("/assistant")}
          >
            Talk to FoodAI <ArrowRight size={16} />
          </button>
        </section>
      </RevealOnScroll>
      <RevealOnScroll className="home-story-reveal">
        <section
          className="home-product-story"
          aria-labelledby="home-story-title"
        >
          <div className="home-product-story-inner">
            <p className="story-overline">A MORE THOUGHTFUL WAY TO ORDER</p>
            <h2 id="home-story-title">
              Made for the
              <br />
              <em>way you eat.</em>
            </h2>
            <p>
              Explore the restaurant’s current menu, ask FoodAI for help, and
              keep track of the orders you choose to place.
            </p>
            <div className="story-capabilities">
              <span>
                <i>01</i> The real menu
              </span>
              <span>
                <i>02</i> FoodAI guidance
              </span>
              <span>
                <i>03</i> Your order history
              </span>
            </div>
            <button
              className="story-cta"
              type="button"
              onClick={() => navigate("/assistant")}
            >
              Find your next meal <ArrowRight size={16} />
            </button>
          </div>
          <div className="story-orbit" aria-hidden="true">
            <span />
            <span />
            <span />
            <b>
              Food
              <br />
              AI
            </b>
          </div>
        </section>
      </RevealOnScroll>
      <RevealOnScroll className="home-insights">
        <OrderingIntelligencePanel
          restaurantName={restaurant}
          subdomain={import.meta.env.VITE_RESTAURANT_SUBDOMAIN || "test"}
        />
      </RevealOnScroll>
    </div>
  );
}

export function MenuPage({
  restaurant,
  items,
  loading,
  error,
  searchQuery,
  setSearchQuery,
  categories,
  selectedCategory,
  onCategory,
  onDetails,
  onAdd,
  onRetry,
  sortOrder,
  setSortOrder,
  cartUpdating = false,
}) {
  const [dietFilter, setDietFilter] = useState("all");
  const [priceFilter, setPriceFilter] = useState("all");
  const [availableOnly, setAvailableOnly] = useState(false);
  const filteredItems = items.filter((item) => {
    const price = Number(item.base_price);
    const matchesDiet =
      dietFilter === "all" ||
      (dietFilter === "vegetarian"
        ? item.is_vegetarian === true
        : item.is_vegetarian === false);
    const matchesPrice =
      priceFilter === "all" ||
      (priceFilter === "under-200"
        ? price < 200
        : priceFilter === "200-400"
          ? price >= 200 && price <= 400
          : price > 400);
    return (
      matchesDiet &&
      matchesPrice &&
      (!availableOnly || isMenuItemAvailable(item))
    );
  });
  const groupedItems = categories
    .filter((category) => category !== "All")
    .map((category) => ({
      category,
      items: filteredItems.filter(
        (item) => getMenuItemCategory(item) === category,
      ),
    }))
    .filter((group) => group.items.length);
  const uncategorizedItems = filteredItems.filter(
    (item) => !getMenuItemCategory(item),
  );
  if (uncategorizedItems.length)
    groupedItems.push({ category: "From the menu", items: uncategorizedItems });
  return (
    <section className="catalog-page">
      <PageHeading kicker={restaurant.toUpperCase()} title="Explore the menu">
        Find something you’ll love, made by the restaurant.
      </PageHeading>
      <div className="catalog-toolbar">
        <SearchBar value={searchQuery} onChange={setSearchQuery} />
        <label className="sort-control">
          <span>Sort by</span>
          <select
            value={sortOrder}
            onChange={(event) => setSortOrder(event.target.value)}
          >
            <option value="recommended">Recommended</option>
            <option value="price-low">Price: low to high</option>
            <option value="price-high">Price: high to low</option>
            <option value="name">Name</option>
          </select>
        </label>
      </div>
      <CategoryNavigation
        categories={categories}
        selected={selectedCategory}
        onSelect={onCategory}
      />
      <div
        className="catalog-diet-filters"
        role="group"
        aria-label="Filter by diet"
      >
        {[
          ["all", "All dishes"],
          ["vegetarian", "Vegetarian"],
          ["non-vegetarian", "Non-vegetarian"],
        ].map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={dietFilter === value}
            className={dietFilter === value ? "is-selected" : ""}
            onClick={() => setDietFilter(value)}
          >
            {label}
          </button>
        ))}
        <label className="sort-control">
          <span>Price</span>
          <select
            aria-label="Filter by price"
            value={priceFilter}
            onChange={(event) => setPriceFilter(event.target.value)}
          >
            <option value="all">Any price</option>
            <option value="under-200">Under ₹200</option>
            <option value="200-400">₹200–₹400</option>
            <option value="over-400">Over ₹400</option>
          </select>
        </label>
        <label className="availability-filter">
          <input
            type="checkbox"
            checked={availableOnly}
            onChange={(event) => setAvailableOnly(event.target.checked)}
          />{" "}
          Available now
        </label>
      </div>
      <div className="catalog-result-label">
        {loading
          ? "Loading dishes"
          : `${filteredItems.length} ${filteredItems.length === 1 ? "dish" : "dishes"}`}
      </div>
      {error ? (
        <div className="menu-state menu-state--error" role="alert">
          <span>{error}</span>
          <button className="text-action" type="button" onClick={onRetry}>
            Try again <ArrowRight size={14} />
          </button>
        </div>
      ) : loading ? (
        <div className="menu-state" role="status">
          <Loader2 className="spin" size={20} />
          Setting the table...
        </div>
      ) : filteredItems.length ? (
        groupedItems.map(({ category, items: group }) => (
          <section
            className="menu-category-section"
            key={category}
            aria-labelledby={`menu-category-${category.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`}
          >
            <header>
              <h2
                id={`menu-category-${category.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`}
              >
                {category}
              </h2>
              <span>
                {group.length} {group.length === 1 ? "dish" : "dishes"}
              </span>
            </header>
            <div className="menu-grid catalog-grid">
              {group.map((item, index) => (
                <FoodCard
                  key={item.id}
                  animationIndex={index}
                  item={item}
                  onDetails={onDetails}
                  onAdd={onAdd}
                  addPending={cartUpdating}
                />
              ))}
            </div>
          </section>
        ))
      ) : (
        <EmptyState title="No dishes found">
          Try a different search, category, or dietary filter.
        </EmptyState>
      )}
    </section>
  );
}

export function RestaurantsPage({
  restaurants,
  total,
  offset,
  facets,
  loading,
  error,
  navigate,
  onParamsChange,
  onRetry,
  favoriteSubdomains = [],
  onToggleFavorite,
  favoritePending = null,
  favoriteLoading = false,
  initialRequest = {},
}) {
  const [query, setQuery] = useState(initialRequest.q || "");
  const [city, setCity] = useState(initialRequest.city || "");
  const [cuisine, setCuisine] = useState(initialRequest.cuisine || "");
  const [locality, setLocality] = useState(initialRequest.locality || "");
  const [deliveryFilter, setDeliveryFilter] = useState(
    initialRequest.delivery || "all",
  );
  const [dietFilter, setDietFilter] = useState(initialRequest.diet || "all");
  const [menuPrice, setMenuPrice] = useState(
    initialRequest.menu_price || "all",
  );
  const [minimumRating, setMinimumRating] = useState(
    initialRequest.min_rating || "",
  );
  const [sortBy, setSortBy] = useState(initialRequest.sort || "name");
  const previousFilters = useRef(
    JSON.stringify([
      query,
      city,
      cuisine,
      locality,
      deliveryFilter,
      dietFilter,
      menuPrice,
      minimumRating,
      sortBy,
    ]),
  );
  const cities = facets?.cities || [];
  const cuisines = facets?.cuisines || [];
  const localities = facets?.localities || [];

  useEffect(() => {
    const signature = JSON.stringify([
      query,
      city,
      cuisine,
      locality,
      deliveryFilter,
      dietFilter,
      menuPrice,
      minimumRating,
      sortBy,
    ]);
    if (signature === previousFilters.current) return undefined;
    previousFilters.current = signature;
    const timer = window.setTimeout(
      () =>
        onParamsChange({
          q: query.trim(),
          city,
          cuisine,
          locality,
          delivery: deliveryFilter,
          diet: dietFilter,
          menu_price: menuPrice,
          min_rating: minimumRating,
          sort: sortBy,
          offset: 0,
        }),
      250,
    );
    return () => window.clearTimeout(timer);
  }, [
    query,
    city,
    cuisine,
    locality,
    deliveryFilter,
    dietFilter,
    menuPrice,
    minimumRating,
    sortBy,
    onParamsChange,
  ]);

  const requestPage = (nextOffset) =>
    onParamsChange({
      q: query.trim(),
      city,
      cuisine,
      locality,
      delivery: deliveryFilter,
      diet: dietFilter,
      menu_price: menuPrice,
      min_rating: minimumRating,
      sort: sortBy,
      offset: nextOffset,
    });
  const pageSize = 12;
  const firstResult = total ? offset + 1 : 0;
  const lastResult = Math.min(offset + restaurants.length, total);
  return (
    <section className="catalog-page restaurants-page">
      <PageHeading kicker="FIND A PLACE TO EAT" title="Restaurants">
        Search restaurant names, cuisines, dishes, categories, and ingredients
        from the catalog. Ratings and delivery details appear only when
        provided.
      </PageHeading>
      <div className="catalog-toolbar">
        <SearchBar
          value={query}
          onChange={setQuery}
          placeholder="Search restaurants, dishes, or cuisine"
          label="Search restaurants"
        />
        <label className="sort-control">
          <span>City</span>
          <select
            aria-label="Filter by city"
            value={city}
            onChange={(event) => setCity(event.target.value)}
          >
            <option value="">All cities</option>
            {cities.map((value) => (
              <option key={value.name} value={value.name}>
                {value.name} ({value.count})
              </option>
            ))}
          </select>
        </label>
        <label className="sort-control">
          <span>Cuisine</span>
          <select
            aria-label="Filter by cuisine"
            value={cuisine}
            onChange={(event) => setCuisine(event.target.value)}
          >
            <option value="">All cuisines</option>
            {cuisines.map((value) => (
              <option key={value.name} value={value.name}>
                {value.name} ({value.count})
              </option>
            ))}
          </select>
        </label>
        <label className="sort-control">
          <span>Locality</span>
          <select
            aria-label="Filter by locality"
            value={locality}
            onChange={(event) => setLocality(event.target.value)}
          >
            <option value="">All localities</option>
            {localities.map((value) => (
              <option key={value.name} value={value.name}>
                {value.name} ({value.count})
              </option>
            ))}
          </select>
        </label>
        <label className="sort-control">
          <span>Delivery</span>
          <select
            aria-label="Filter by delivery availability"
            value={deliveryFilter}
            onChange={(event) => setDeliveryFilter(event.target.value)}
          >
            <option value="all">Any status</option>
            <option value="available">Available</option>
            <option value="unavailable">Unavailable</option>
          </select>
        </label>
        <label className="sort-control">
          <span>Diet</span>
          <select
            aria-label="Filter by menu diet"
            value={dietFilter}
            onChange={(event) => setDietFilter(event.target.value)}
          >
            <option value="all">Any menu</option>
            <option value="vegetarian">Vegetarian options</option>
            <option value="non-vegetarian">Non-vegetarian options</option>
          </select>
        </label>
        <label className="sort-control">
          <span>Menu price</span>
          <select
            aria-label="Filter by menu item price"
            value={menuPrice}
            onChange={(event) => setMenuPrice(event.target.value)}
          >
            <option value="all">Any price</option>
            <option value="under-200">Has items under ₹200</option>
            <option value="200-400">Has items ₹200–₹400</option>
            <option value="over-400">Has items over ₹400</option>
          </select>
        </label>
        <label className="sort-control">
          <span>Minimum rating</span>
          <select
            aria-label="Filter by minimum rating"
            value={minimumRating}
            onChange={(event) => setMinimumRating(event.target.value)}
          >
            <option value="">Any rating</option>
            <option value="3">3.0+</option>
            <option value="4">4.0+</option>
            <option value="4.5">4.5+</option>
          </select>
        </label>
        <label className="sort-control">
          <span>Sort by</span>
          <select
            aria-label="Sort restaurants"
            value={sortBy}
            onChange={(event) => setSortBy(event.target.value)}
          >
            <option value="name">Name</option>
            <option value="rating">Rating</option>
            <option value="delivery-time">Delivery estimate</option>
            <option value="minimum-order">Minimum order</option>
          </select>
        </label>
      </div>
      {error ? (
        <div className="menu-state menu-state--error" role="alert">
          <span>{error}</span>
          <button className="text-action" type="button" onClick={onRetry}>
            Try again <ArrowRight size={14} />
          </button>
        </div>
      ) : loading ? (
        <div className="menu-state" role="status">
          <Loader2 className="spin" size={20} />
          Finding restaurants...
        </div>
      ) : restaurants.length ? (
        <div className="restaurant-grid">
          {restaurants.map((restaurant) => {
            const isFavorite = favoriteSubdomains.includes(
              restaurant.subdomain,
            );
            const favoriteBusy = favoritePending === restaurant.subdomain;
            return (
              <article className="restaurant-card" key={restaurant.subdomain}>
                <p className="eyebrow">
                  {restaurant.listing_type === "demo"
                    ? "DEMO LISTING"
                    : "RESTAURANT"}
                </p>
                <h2>{restaurant.name}</h2>
                <p>
                  {(restaurant.cuisine_types || []).join(" · ") ||
                    "Cuisine details unavailable"}
                </p>
                <p>
                  {[restaurant.locality, restaurant.city]
                    .filter(Boolean)
                    .join(" · ") || "Location data not available"}
                </p>
                <p>
                  {restaurant.item_count
                    ? `${restaurant.item_count} menu items`
                    : "Menu not yet verified"}
                </p>
                {restaurant.menu_price_min != null && (
                  <p>
                    Menu items from {formatCurrency(restaurant.menu_price_min)}
                  </p>
                )}
                {restaurant.average_rating != null && (
                  <p>
                    Rating {Number(restaurant.average_rating).toFixed(1)} / 5
                  </p>
                )}
                {restaurant.delivery_estimate_minutes != null && (
                  <p>
                    {restaurant.delivery_estimate_minutes} min estimated
                    delivery
                  </p>
                )}
                {restaurant.delivery_available === true && (
                  <p>Delivery available</p>
                )}
                {restaurant.delivery_available === false && (
                  <p>Delivery unavailable</p>
                )}
                <div className="restaurant-card-actions">
                  {Number.isFinite(restaurant.latitude) &&
                    Number.isFinite(restaurant.longitude) && (
                      <a
                        className="text-action"
                        href={`https://www.openstreetmap.org/?mlat=${restaurant.latitude}&mlon=${restaurant.longitude}#map=17/${restaurant.latitude}/${restaurant.longitude}`}
                        target="_blank"
                        rel="noreferrer"
                      >
                        <MapPin size={14} /> View location
                      </a>
                    )}
                  <button
                    className="primary-action"
                    type="button"
                    onClick={() =>
                      navigate(
                        `/restaurants/${encodeURIComponent(restaurant.subdomain)}`,
                      )
                    }
                  >
                    View restaurant <ArrowRight size={15} />
                  </button>
                  <button
                    className="favorite-toggle"
                    type="button"
                    disabled={
                      favoriteBusy || favoriteLoading || !onToggleFavorite
                    }
                    aria-pressed={isFavorite}
                    aria-label={`${isFavorite ? "Remove" : "Save"} ${restaurant.name} ${isFavorite ? "from" : "to"} favorites`}
                    onClick={() => onToggleFavorite(restaurant.subdomain)}
                  >
                    <Heart
                      size={16}
                      fill={isFavorite ? "currentColor" : "none"}
                    />
                    {favoriteBusy ? "Saving…" : isFavorite ? "Saved" : "Save"}
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      ) : (
        <EmptyState
          title={
            total
              ? "No restaurants on this page"
              : query ||
                  city ||
                  cuisine ||
                  locality ||
                  deliveryFilter !== "all" ||
                  dietFilter !== "all" ||
                  menuPrice !== "all" ||
                  minimumRating
                ? "No restaurants match those filters"
                : "No restaurants are available"
          }
        >
          Try another search or clear a filter.
        </EmptyState>
      )}
      {!error && total > 0 && (
        <nav
          className="restaurant-pagination"
          aria-label="Restaurant result pages"
        >
          <span>
            Showing {firstResult}–{lastResult} of {total}
          </span>
          <div>
            <button
              type="button"
              className="secondary-action"
              aria-label="Previous restaurant page"
              disabled={offset <= 0 || loading}
              onClick={() => requestPage(Math.max(0, offset - pageSize))}
            >
              Previous
            </button>
            <button
              type="button"
              className="secondary-action"
              aria-label="Next restaurant page"
              disabled={offset + pageSize >= total || loading}
              onClick={() => requestPage(offset + pageSize)}
            >
              Next
            </button>
          </div>
        </nav>
      )}
    </section>
  );
}

export function SavedRestaurantsPage({
  favorites,
  loading,
  error,
  onRetry,
  onRemove,
  favoritePending,
  navigate,
}) {
  return (
    <section className="catalog-page restaurants-page">
      <PageHeading kicker="SAVED FOR LATER" title="Your favorites">
        Restaurants you saved to your account.
      </PageHeading>
      {error && (
        <div className="menu-state menu-state--error" role="alert">
          <span>{error}</span>
          <button className="text-action" type="button" onClick={onRetry}>
            Try again <ArrowRight size={14} />
          </button>
        </div>
      )}
      {loading ? (
        <div className="menu-state" role="status">
          <Loader2 className="spin" size={20} />
          Loading saved restaurants...
        </div>
      ) : favorites.length ? (
        <div className="restaurant-grid">
          {favorites.map((favorite) => (
            <article className="restaurant-card" key={favorite.subdomain}>
              <p className="eyebrow">YOUR FAVORITE</p>
              <h2>{favorite.name}</h2>
              <div className="restaurant-card-actions">
                <button
                  className="primary-action"
                  type="button"
                  onClick={() =>
                    navigate(
                      `/restaurants/${encodeURIComponent(favorite.subdomain)}`,
                    )
                  }
                >
                  View restaurant <ArrowRight size={15} />
                </button>
                <button
                  className="favorite-toggle"
                  type="button"
                  disabled={favoritePending === favorite.subdomain}
                  onClick={() => onRemove(favorite.subdomain)}
                >
                  <Heart size={16} fill="currentColor" />
                  {favoritePending === favorite.subdomain
                    ? "Removing…"
                    : "Remove"}
                </button>
              </div>
            </article>
          ))}
        </div>
      ) : (
        !error && (
          <EmptyState title="No saved restaurants yet">
            Save a restaurant from discovery and it will appear here.
          </EmptyState>
        )
      )}
    </section>
  );
}

export function RestaurantDetailsPage({
  restaurant,
  restaurantMetadata,
  subdomain,
  items,
  loading,
  error,
  searchQuery,
  setSearchQuery,
  categories,
  selectedCategory,
  onCategory,
  onDetails,
  onAdd,
  onRetry,
  sortOrder,
  setSortOrder,
  navigate,
  cartUpdating = false,
  isFavorite = false,
  onToggleFavorite,
  favoritePending = false,
  favoriteLoading = false,
}) {
  const [dietFilter, setDietFilter] = useState("all");
  const [priceFilter, setPriceFilter] = useState("all");
  const [availableOnly, setAvailableOnly] = useState(false);
  const filteredItems = items.filter((item) => {
    const price = Number(item.base_price);
    const matchesDiet =
      dietFilter === "all" ||
      (dietFilter === "vegetarian"
        ? item.is_vegetarian === true
        : item.is_vegetarian === false);
    const matchesPrice =
      priceFilter === "all" ||
      (priceFilter === "under-200"
        ? price < 200
        : priceFilter === "200-400"
          ? price >= 200 && price <= 400
          : price > 400);
    return (
      matchesDiet &&
      matchesPrice &&
      (!availableOnly || isMenuItemAvailable(item))
    );
  });
  const groupedItems = categories
    .filter((category) => category !== "All")
    .map((category) => ({
      category,
      items: filteredItems.filter(
        (item) => getMenuItemCategory(item) === category,
      ),
    }))
    .filter((group) => group.items.length);
  const [reviewData, setReviewData] = useState(null);
  const [reviewError, setReviewError] = useState("");
  const [reviewLoading, setReviewLoading] = useState(true);
  const [reviewSaving, setReviewSaving] = useState(false);
  const [reviewOrderId, setReviewOrderId] = useState("");
  const [reviewRating, setReviewRating] = useState("5");
  const [reviewText, setReviewText] = useState("");
  const [reviewNotice, setReviewNotice] = useState("");

  useEffect(() => {
    let active = true;
    apiRequest(`/api/restaurants/${encodeURIComponent(subdomain)}/reviews`)
      .then(async (response) => {
        const data = await response.json().catch(() => null);
        if (!response.ok)
          throw new Error(data?.detail || "Reviews could not be loaded.");
        if (active) setReviewData(data);
      })
      .catch((requestError) => {
        if (active)
          setReviewError(
            requestError.message || "Reviews could not be loaded.",
          );
      })
      .finally(() => {
        if (active) setReviewLoading(false);
      });
    return () => {
      active = false;
    };
  }, [subdomain]);

  async function submitReview(event) {
    event.preventDefault();
    setReviewSaving(true);
    setReviewError("");
    setReviewNotice("");
    try {
      const response = await apiRequest(
        `/api/restaurants/${encodeURIComponent(subdomain)}/reviews`,
        {
          method: "POST",
          body: JSON.stringify({
            order_id: reviewOrderId,
            rating: Number(reviewRating),
            review_text: reviewText,
          }),
        },
      );
      const data = await response.json().catch(() => null);
      if (!response.ok)
        throw new Error(data?.detail || "Your review could not be submitted.");
      const refreshed = await apiRequest(
        `/api/restaurants/${encodeURIComponent(subdomain)}/reviews`,
      );
      const refreshedData = await refreshed.json().catch(() => null);
      if (!refreshed.ok)
        throw new Error(
          refreshedData?.detail ||
            "Your review was saved, but the updated reviews could not be loaded.",
        );
      setReviewData(refreshedData);
      setReviewText("");
      setReviewOrderId("");
      setReviewNotice("Your verified review was submitted.");
    } catch (requestError) {
      setReviewError(
        requestError.message || "Your review could not be submitted.",
      );
    } finally {
      setReviewSaving(false);
    }
  }

  return (
    <section
      className="catalog-page restaurant-detail-page"
      data-restaurant-subdomain={subdomain}
    >
      <button
        className="back-link"
        type="button"
        onClick={() => navigate("/restaurants")}
      >
        <ArrowLeft size={15} /> All restaurants
      </button>
      <PageHeading
        kicker={
          restaurantMetadata?.listing_type === "demo"
            ? "DEMO LISTING"
            : "RESTAURANT"
        }
        title={restaurant}
      >
        {loading
          ? "Loading the current menu…"
          : restaurantMetadata?.address
            ? `${restaurantMetadata.address}${items.length ? ` · ${items.length} menu items across ${Math.max(categories.length - 1, 0)} categories` : " · Menu not yet verified"}`
            : `${items.length} menu items across ${Math.max(categories.length - 1, 0)} categories.`}
      </PageHeading>
      <div className="restaurant-detail-actions">
        {restaurantMetadata?.cuisine_types?.length > 0 && (
          <span>{restaurantMetadata.cuisine_types.join(" · ")}</span>
        )}
        {restaurantMetadata?.average_rating != null && (
          <span>
            Rating {Number(restaurantMetadata.average_rating).toFixed(1)} / 5
          </span>
        )}
        {restaurantMetadata?.delivery_estimate_minutes && (
          <span>
            {restaurantMetadata.delivery_estimate_minutes} min estimated
            delivery
          </span>
        )}
        {restaurantMetadata?.delivery_available === false && (
          <span>Delivery unavailable</span>
        )}
        {restaurantMetadata?.minimum_order_value != null && (
          <span>
            Minimum order{" "}
            {formatCurrency(restaurantMetadata.minimum_order_value)}
          </span>
        )}
        <button
          className="favorite-toggle"
          type="button"
          disabled={favoritePending || favoriteLoading || !onToggleFavorite}
          aria-pressed={isFavorite}
          aria-label={`${isFavorite ? "Remove" : "Save"} ${restaurant} ${isFavorite ? "from" : "to"} favorites`}
          onClick={onToggleFavorite}
        >
          <Heart size={16} fill={isFavorite ? "currentColor" : "none"} />
          {favoritePending
            ? "Saving…"
            : isFavorite
              ? "Saved"
              : "Save restaurant"}
        </button>
      </div>
      <div className="catalog-toolbar">
        <SearchBar
          value={searchQuery}
          onChange={setSearchQuery}
          placeholder="Search dishes or ingredients"
        />
        <label className="sort-control">
          <span>Sort by</span>
          <select
            value={sortOrder}
            onChange={(event) => setSortOrder(event.target.value)}
          >
            <option value="recommended">Recommended</option>
            <option value="price-low">Price: low to high</option>
            <option value="price-high">Price: high to low</option>
            <option value="name">Name</option>
          </select>
        </label>
      </div>
      <CategoryNavigation
        categories={categories}
        selected={selectedCategory}
        onSelect={onCategory}
      />
      <div
        className="catalog-diet-filters"
        role="group"
        aria-label="Filter menu"
      >
        <span className="filter-group-label">Diet</span>
        {[
          ["all", "All dishes"],
          ["vegetarian", "Vegetarian"],
          ["non-vegetarian", "Non-vegetarian"],
        ].map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={dietFilter === value}
            className={dietFilter === value ? "is-selected" : ""}
            onClick={() => setDietFilter(value)}
          >
            {label}
          </button>
        ))}
        <label className="sort-control">
          <span>Price</span>
          <select
            aria-label="Filter by price"
            value={priceFilter}
            onChange={(event) => setPriceFilter(event.target.value)}
          >
            <option value="all">Any price</option>
            <option value="under-200">Under ₹200</option>
            <option value="200-400">₹200–₹400</option>
            <option value="over-400">Over ₹400</option>
          </select>
        </label>
        <label className="availability-filter">
          <input
            type="checkbox"
            checked={availableOnly}
            onChange={(event) => setAvailableOnly(event.target.checked)}
          />{" "}
          Available now
        </label>
      </div>
      <div className="catalog-result-label">
        {loading
          ? "Loading dishes"
          : `${filteredItems.length} ${filteredItems.length === 1 ? "dish" : "dishes"}`}
      </div>
      {error ? (
        <div className="menu-state menu-state--error" role="alert">
          <span>{error}</span>
          <button className="text-action" type="button" onClick={onRetry}>
            Try again <ArrowRight size={14} />
          </button>
        </div>
      ) : loading ? (
        <div className="menu-state" role="status">
          <Loader2 className="spin" size={20} />
          Loading dishes...
        </div>
      ) : groupedItems.length ? (
        groupedItems.map(({ category, items: group }) => (
          <section className="menu-category-section" key={category}>
            <header>
              <h2>{category}</h2>
              <span>
                {group.length} {group.length === 1 ? "dish" : "dishes"}
              </span>
            </header>
            <div className="menu-grid catalog-grid">
              {group.map((item, index) => (
                <FoodCard
                  key={item.id}
                  animationIndex={index}
                  item={item}
                  onDetails={onDetails}
                  onAdd={onAdd}
                  addPending={cartUpdating}
                />
              ))}
            </div>
          </section>
        ))
      ) : (
        <EmptyState
          title={
            restaurantMetadata?.listing_type === "demo"
              ? "Menu not yet verified"
              : "No dishes found"
          }
        >
          {restaurantMetadata?.listing_type === "demo"
            ? "This is a location discovery listing. FoodAI does not yet have a verified menu or ordering integration for this business."
            : "Try another search, category, or diet filter."}
        </EmptyState>
      )}
      <section
        className="restaurant-reviews"
        aria-labelledby="restaurant-reviews-title"
      >
        <header>
          <div>
            <p className="eyebrow">FROM VERIFIED ORDERS</p>
            <h2 id="restaurant-reviews-title">Customer reviews</h2>
          </div>
          {reviewData?.average_rating != null && (
            <strong>
              {reviewData.average_rating} / 5 · {reviewData.total} reviews
            </strong>
          )}
        </header>
        {reviewError && (
          <p className="page-error" role="alert">
            {reviewError}
          </p>
        )}
        {reviewNotice && (
          <p className="page-success" role="status">
            {reviewNotice}
          </p>
        )}
        {reviewLoading ? (
          <p role="status">Loading reviews…</p>
        ) : reviewData?.reviews?.length ? (
          <div className="review-list">
            {reviewData.reviews.map((review) => (
              <article className="review-card" key={review.id}>
                <p
                  className="review-rating"
                  aria-label={`${review.rating} out of 5 stars`}
                >
                  {"★".repeat(review.rating)}
                  {"☆".repeat(5 - review.rating)} <span>Verified purchase</span>
                </p>
                <p>{review.review_text}</p>
                <small>
                  {new Date(review.created_at).toLocaleDateString()}
                </small>
              </article>
            ))}
          </div>
        ) : (
          !reviewError && <p>No verified reviews yet.</p>
        )}
        {!reviewLoading && reviewData?.eligible_orders?.length > 0 && (
          <form className="review-form" onSubmit={submitReview}>
            <h3>Review a completed order</h3>
            <label>
              Completed order
              <select
                required
                value={reviewOrderId}
                onChange={(event) => setReviewOrderId(event.target.value)}
              >
                <option value="">Choose an order</option>
                {reviewData.eligible_orders.map((order) => (
                  <option key={order.order_id} value={order.order_id}>
                    {order.order_id}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Rating
              <select
                required
                value={reviewRating}
                onChange={(event) => setReviewRating(event.target.value)}
              >
                <option value="5">5 — Excellent</option>
                <option value="4">4 — Good</option>
                <option value="3">3 — Okay</option>
                <option value="2">2 — Poor</option>
                <option value="1">1 — Bad</option>
              </select>
            </label>
            <label>
              Your review
              <textarea
                required
                minLength={1}
                maxLength={1000}
                value={reviewText}
                onChange={(event) => setReviewText(event.target.value)}
              />
            </label>
            <button
              className="primary-action"
              type="submit"
              disabled={reviewSaving || !reviewOrderId || !reviewText.trim()}
            >
              {reviewSaving ? "Submitting…" : "Submit verified review"}
            </button>
          </form>
        )}
        {!reviewLoading && reviewData?.eligible_orders?.length === 0 && (
          <p>
            Only orders with a recorded completed or delivered status qualify.
            No eligible orders were found for this restaurant.
          </p>
        )}
      </section>
    </section>
  );
}

export function DishDetailsPage({
  item,
  selectedVariation,
  setSelectedVariation,
  quantity,
  setQuantity,
  onAdd,
  navigate,
  adding = false,
  remainingQuantity = 99,
}) {
  if (!item)
    return (
      <EmptyState title="Dish not found" action={() => navigate("/menu")}>
        This dish isn’t available in the current menu.
      </EmptyState>
    );
  const variations = Array.isArray(item.variations) ? item.variations : [];
  const available = isMenuItemAvailable(item);
  const price = selectedVariation?.price ?? item.base_price;
  return (
    <section className="dish-page">
      <button
        className="back-link"
        type="button"
        onClick={() => navigate("/menu")}
      >
        <ArrowLeft size={15} /> Back to menu
      </button>
      <div className="dish-layout">
        <div className="dish-image">
          <FoodImage item={item} variant="detail" />
        </div>
        <div className="dish-content">
          <p className="eyebrow">
            {item.category || item.category_name || "FROM THE MENU"}
          </p>
          <h1>{item.title}</h1>
          <p className="dish-description">
            {item.description ||
              "Details and ingredients are provided by the restaurant."}
          </p>
          <strong className="dish-price">{formatCurrency(price)}</strong>
          {variations.length > 0 && (
            <fieldset className="dish-options">
              <legend>Choose an option</legend>
              {variations.map((variation) => (
                <label
                  className={`dish-option${selectedVariation?.id === variation.id ? " is-selected" : ""}`}
                  key={variation.id}
                >
                  <input
                    type="radio"
                    name="dish-variation"
                    checked={selectedVariation?.id === variation.id}
                    onChange={() => setSelectedVariation(variation)}
                  />
                  <span>{variation.name}</span>
                  <strong>{formatCurrency(variation.price)}</strong>
                </label>
              ))}
            </fieldset>
          )}
          <div className="dish-purchase-row">
            <div className="dish-quantity">
              <span>Quantity</span>
              <div>
                <button
                  type="button"
                  aria-label="Decrease quantity"
                  disabled={quantity <= 1 || adding}
                  onClick={() =>
                    setQuantity((value) => Math.max(1, Number(value) - 1))
                  }
                >
                  <Minus size={14} />
                </button>
                <strong aria-live="polite">{quantity}</strong>
                <button
                  type="button"
                  aria-label={`Increase quantity, maximum ${Math.min(99, remainingQuantity)} for this cart line`}
                  disabled={
                    adding || quantity >= Math.min(99, remainingQuantity)
                  }
                  onClick={() =>
                    setQuantity((value) =>
                      Math.min(
                        Math.min(99, remainingQuantity),
                        Number(value) + 1,
                      ),
                    )
                  }
                >
                  <Plus size={14} />
                </button>
              </div>
            </div>
            <button
              className="primary-action"
              type="button"
              onClick={() => onAdd(item, quantity)}
              disabled={
                !available ||
                adding ||
                remainingQuantity < quantity ||
                (variations.length > 0 && !selectedVariation)
              }
              aria-busy={adding || undefined}
            >
              <ShoppingCart size={16} /> {adding ? "Adding…" : "Add to cart"}
            </button>
          </div>
          {remainingQuantity < 1 && (
            <p className="availability-message" role="status">
              This cart line has reached the limit of 99 units.
            </p>
          )}
          {!available && (
            <p className="availability-message">
              This item is currently unavailable.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function CouponOffersPanel({
  couponCode,
  couponPreview,
  couponError,
  onApply,
  onRemove,
}) {
  const [offers, setOffers] = useState([]);
  const [code, setCode] = useState(couponCode || "");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [applying, setApplying] = useState(false);

  useEffect(() => {
    let active = true;
    apiRequest("/api/offers")
      .then(async (response) => {
        const data = await response.json().catch(() => null);
        if (!response.ok || !Array.isArray(data?.offers)) {
          throw new Error(
            data?.detail?.message ||
              data?.detail ||
              "Available offers could not be loaded.",
          );
        }
        if (active) setOffers(data.offers);
      })
      .catch((error) => {
        if (active)
          setLoadError(
            error.message || "Available offers could not be loaded.",
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [loadAttempt]);

  async function apply(value = code) {
    const normalized = String(value || "")
      .trim()
      .toUpperCase();
    if (!normalized || applying) return;
    setApplying(true);
    try {
      if (await onApply(normalized)) setCode(normalized);
    } finally {
      setApplying(false);
    }
  }

  return (
    <section
      className="coupon-offers-card"
      aria-labelledby="coupon-offers-title"
    >
      <p className="eyebrow">OFFERS</p>
      <h2 id="coupon-offers-title">Coupons for your order</h2>
      {couponCode ? (
        <div className="coupon-applied" role="status">
          <div>
            <strong>{couponCode} applied</strong>
            <span>
              {couponPreview?.description ||
                "This coupon will be revalidated at checkout."}
            </span>
          </div>
          <button
            type="button"
            className="text-action"
            onClick={onRemove}
            disabled={applying}
          >
            Remove
          </button>
        </div>
      ) : (
        <form
          className="coupon-entry"
          onSubmit={(event) => {
            event.preventDefault();
            void apply();
          }}
        >
          <label htmlFor="coupon-code">Coupon code</label>
          <div>
            <input
              id="coupon-code"
              value={code}
              maxLength={64}
              autoComplete="off"
              onChange={(event) => setCode(event.target.value)}
              placeholder="Enter code"
            />
            <button
              className="secondary-action"
              type="submit"
              disabled={!code.trim() || applying}
            >
              {applying ? "Checking…" : "Apply"}
            </button>
          </div>
        </form>
      )}
      {couponError && (
        <p className="coupon-feedback is-error" role="alert">
          {couponError}
        </p>
      )}
      {loading ? (
        <p className="coupon-load-state" role="status">
          <Loader2 className="spin" size={16} />
          Loading available offers…
        </p>
      ) : loadError ? (
        <div className="coupon-load-state is-error" role="alert">
          {loadError}
          <button
            type="button"
            className="text-action"
            onClick={() => {
              setLoadError("");
              setLoading(true);
              setLoadAttempt((attempt) => attempt + 1);
            }}
          >
            Try again
          </button>
        </div>
      ) : offers.length ? (
        <ul className="coupon-offer-list">
          {offers.map((offer) => (
            <li key={offer.code}>
              <div>
                <strong>{offer.code}</strong>
                <span>{offer.description}</span>
                <small>
                  {offer.minimum_order_value &&
                  Number(offer.minimum_order_value) > 0
                    ? `Minimum order ₹${Number(offer.minimum_order_value).toFixed(2)}`
                    : "No minimum order"}
                  {offer.maximum_discount
                    ? ` · Maximum discount ₹${Number(offer.maximum_discount).toFixed(2)}`
                    : ""}
                  {offer.expires_at
                    ? ` · Expires ${new Date(offer.expires_at).toLocaleDateString()}`
                    : ""}
                </small>
              </div>
              <button
                type="button"
                className="text-action"
                onClick={() => {
                  setCode(offer.code);
                  void apply(offer.code);
                }}
                disabled={applying || couponCode === offer.code}
              >
                {couponCode === offer.code ? "Applied" : "Apply"}
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="coupon-load-state">
          No coupons are available for this restaurant right now.
        </p>
      )}
    </section>
  );
}

export function LoyaltyPanel({
  redemptionPoints = 0,
  redemptionError = "",
  onApplyRedemption,
  onRemoveRedemption,
  allowRedemption = false,
}) {
  const [account, setAccount] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [pointsInputState, setPointsInputState] = useState(() => ({
    selection: redemptionPoints,
    value: String(redemptionPoints || ""),
  }));
  const pointsInput =
    pointsInputState.selection === redemptionPoints
      ? pointsInputState.value
      : String(redemptionPoints || "");
  const [applyingPoints, setApplyingPoints] = useState(false);

  useEffect(() => {
    let active = true;
    apiRequest("/api/offers/loyalty")
      .then(async (response) => {
        const data = await response.json().catch(() => null);
        if (!response.ok || !data || !Number.isInteger(data.available_points)) {
          throw new Error(
            data?.detail || "Your rewards account could not be loaded.",
          );
        }
        if (active) setAccount(data);
      })
      .catch((loadError) => {
        if (active)
          setError(
            loadError.message || "Your rewards account could not be loaded.",
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [loadAttempt]);

  async function submitRedemption(event) {
    event.preventDefault();
    if (!onApplyRedemption || applyingPoints) return;
    const points = Number(pointsInput);
    if (!Number.isSafeInteger(points) || points <= 0) return;
    setApplyingPoints(true);
    try {
      await onApplyRedemption(points);
    } finally {
      setApplyingPoints(false);
    }
  }

  function removeRedemption() {
    setPointsInputState({ selection: redemptionPoints, value: "" });
    onRemoveRedemption?.();
  }

  return (
    <section className="loyalty-card" aria-labelledby="loyalty-card-title">
      <p className="eyebrow">REWARDS</p>
      <h2 id="loyalty-card-title">Your loyalty points</h2>
      {loading ? (
        <p className="loyalty-load-state" role="status">
          <Loader2 className="spin" size={16} />
          Loading rewards…
        </p>
      ) : error ? (
        <div className="loyalty-load-state is-error" role="alert">
          {error}
          <button
            type="button"
            className="text-action"
            onClick={() => {
              setError("");
              setLoading(true);
              setLoadAttempt((attempt) => attempt + 1);
            }}
          >
            Try again
          </button>
        </div>
      ) : (
        <>
          <div className="loyalty-balance">
            <strong>{account.available_points}</strong>
            <span>available points</span>
          </div>
          {!account.enabled && (
            <p className="loyalty-note">
              Rewards are not active yet. Points will appear here after the
              loyalty program is configured and an eligible order is completed.
            </p>
          )}
          {allowRedemption &&
            account.enabled &&
            !account.redemption_configured && (
              <p className="loyalty-note">
                Point redemption is not currently configured.
              </p>
            )}
          {allowRedemption &&
            account.enabled &&
            account.redemption_configured && (
              <form
                className="loyalty-redemption-form"
                onSubmit={submitRedemption}
              >
                <label htmlFor="loyalty-points-to-redeem">
                  Points to redeem
                </label>
                <div>
                  <input
                    id="loyalty-points-to-redeem"
                    type="number"
                    min={account.minimum_redemption_points}
                    max={Math.min(
                      account.max_redemption_points_per_order,
                      account.available_points,
                    )}
                    step="1"
                    value={pointsInput}
                    onChange={(event) =>
                      setPointsInputState({
                        selection: redemptionPoints,
                        value: event.target.value,
                      })
                    }
                    disabled={
                      applyingPoints ||
                      account.available_points <
                        account.minimum_redemption_points
                    }
                  />
                  <button
                    type="submit"
                    className="secondary-action"
                    disabled={
                      applyingPoints ||
                      !pointsInput ||
                      account.available_points <
                        account.minimum_redemption_points
                    }
                  >
                    {applyingPoints ? "Checking…" : "Preview points"}
                  </button>
                </div>
                {redemptionPoints > 0 && (
                  <p className="loyalty-note" role="status">
                    {redemptionPoints} points selected for this checkout.
                    <button
                      type="button"
                      className="text-action"
                      onClick={removeRedemption}
                      disabled={applyingPoints}
                    >
                      Remove
                    </button>
                  </p>
                )}
                {redemptionError && (
                  <p className="coupon-feedback is-error" role="alert">
                    {redemptionError}
                  </p>
                )}
              </form>
            )}
          {account.transactions?.length > 0 && (
            <ul className="loyalty-activity">
              {account.transactions.slice(0, 5).map((transaction) => (
                <li key={transaction.id}>
                  <span>{transaction.description}</span>
                  <strong>
                    {transaction.points > 0 ? "+" : ""}
                    {transaction.points}
                  </strong>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

export function CartPage({
  cart,
  cartCount,
  menu,
  subtotal,
  updating,
  loading = false,
  loadError = "",
  onRetry,
  onAdd,
  onDecrease,
  onRemove,
  onClear,
  navigate,
  couponCode,
  couponPreview,
  couponError,
  onApplyCoupon,
  onRemoveCoupon,
}) {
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

  if (!cart.length)
    return (
      <section className="cart-page">
        <PageHeading kicker="YOUR ORDER" title="Your cart" />
        {loadError && (
          <div className="page-error" role="alert">
            {loadError}
            <button type="button" onClick={onRetry}>
              Refresh cart
            </button>
          </div>
        )}
        {loading ? (
          <div className="menu-state" role="status">
            <Loader2 className="spin" size={20} />
            Loading your saved cart…
          </div>
        ) : (
          <>
            <aside
              className="cart-empty-summary"
              role="complementary"
              aria-label="Cart summary"
            >
              <span className="cart-count">{cartCount} items</span>
            </aside>
            <EmptyState
              title="Your cart is empty"
              action={() => navigate("/menu")}
            >
              Choose a dish from the menu to get started.
            </EmptyState>
          </>
        )}
      </section>
    );
  return (
    <section className="cart-page">
      <PageHeading kicker="YOUR ORDER" title="Your cart">
        Review your dishes before checkout.
      </PageHeading>
      {loadError && (
        <div className="page-error" role="alert">
          {loadError}
          <button type="button" onClick={onRetry}>
            Refresh cart
          </button>
        </div>
      )}
      {updating && (
        <div className="cart-updating-message" role="status">
          <Loader2 className="spin" size={16} /> Saving your cart…
        </div>
      )}
      <div className="cart-page-layout">
        <div className="cart-page-items">
          {cart.map((item) => {
            const menuItem =
              menu.find((entry) => String(entry.id) === String(item.item_id)) ||
              item;
            const removing = removingItemIds.has(item.id);
            const atLimit = Number(item.quantity) >= 99;
            return (
              <article
                className={`cart-page-item cart-item${removing ? " is-removing" : ""}`}
                aria-busy={removing || undefined}
                inert={removing}
                key={item.id}
              >
                <FoodImage item={menuItem} variant="cart" />
                <div className="cart-page-item-info">
                  <h2>{item.title}</h2>
                  {item.variation?.name &&
                    item.variation.name !== "no_variant" && (
                      <span>{item.variation.name}</span>
                    )}
                  <strong>{formatCurrency(item.base_price)} each</strong>
                </div>
                <div className="quantity-controls">
                  <button
                    type="button"
                    disabled={updating}
                    onClick={() =>
                      item.quantity <= 1 ? removeLine(item) : onDecrease(item)
                    }
                    aria-label={`Decrease quantity of ${item.title}`}
                  >
                    <Minus size={13} />
                  </button>
                  <span
                    className="cart-quantity-value"
                    aria-live="polite"
                    key={item.quantity}
                  >
                    {item.quantity}
                  </span>
                  <button
                    type="button"
                    disabled={updating || atLimit}
                    onClick={() => onAdd(item, 1)}
                    aria-label={
                      atLimit
                        ? `Maximum quantity 99 for ${item.title}`
                        : `Increase quantity of ${item.title}`
                    }
                  >
                    <Plus size={13} />
                  </button>
                  <button
                    type="button"
                    className="delete-button"
                    disabled={updating}
                    onClick={() => void removeLine(item)}
                    aria-label={`Remove ${item.title}`}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </article>
            );
          })}
          <button
            type="button"
            className="text-action cart-clear-link"
            onClick={onClear}
            disabled={updating}
          >
            Clear cart
          </button>
          <CouponOffersPanel
            couponCode={couponCode}
            couponPreview={couponPreview}
            couponError={couponError}
            onApply={onApplyCoupon}
            onRemove={onRemoveCoupon}
          />
        </div>
        <aside
          className="cart-page-summary"
          role="complementary"
          aria-label="Cart summary"
        >
          <div className="cart-page-count">
            <span>Items</span>
            <strong key={cartCount}>{cartCount} items</strong>
          </div>
          <CartSummary
            subtotal={subtotal}
            navigate={navigate}
            priceBreakdown={couponPreview?.price_breakdown}
          />
        </aside>
      </div>
    </section>
  );
}

export function CartSummary({
  subtotal,
  navigate,
  checkout = false,
  onCheckout,
  loading = false,
  priceBreakdown,
  substitutionPreference,
  onSubstitutionPreferenceChange,
}) {
  const previewMatchesCart =
    priceBreakdown &&
    Math.abs(Number(priceBreakdown.item_subtotal) - Number(subtotal)) < 0.005;
  const hasDiscount =
    previewMatchesCart &&
    (Number(priceBreakdown.promotion_discount) > 0 ||
      Number(priceBreakdown.loyalty_discount) > 0);
  return (
    <aside className="cart-summary-card">
      <p className="eyebrow">ORDER SUMMARY</p>
      <div className="cart-total">
        <span>Item subtotal</span>
        <strong className="cart-subtotal-value" key={subtotal}>
          {formatCurrency(subtotal)}
        </strong>
      </div>
      {hasDiscount && (
        <>
          <div className="cart-total">
            <span>Coupon-eligible subtotal</span>
            <strong>{formatCurrency(priceBreakdown.eligible_subtotal)}</strong>
          </div>
          {Number(priceBreakdown.promotion_discount) > 0 && (
            <div className="cart-total">
              <span>Coupon discount</span>
              <strong>
                −{formatCurrency(priceBreakdown.promotion_discount)}
              </strong>
            </div>
          )}
          {Number(priceBreakdown.loyalty_discount) > 0 && (
            <div className="cart-total">
              <span>Loyalty discount</span>
              <strong>
                −{formatCurrency(priceBreakdown.loyalty_discount)}
              </strong>
            </div>
          )}
          <div className="cart-total">
            <span>Estimated total</span>
            <strong>{formatCurrency(priceBreakdown.final_total)}</strong>
          </div>
        </>
      )}
      {priceBreakdown && !previewMatchesCart && (
        <p className="cart-summary-note">
          Your cart changed. Discounts will be revalidated at checkout.
        </p>
      )}
      <p className="cart-summary-note">
        Delivery charges are not currently priced in checkout. Any coupon or
        points redemption is validated again using current menu prices before
        the order is placed.
      </p>
      {checkout && onSubstitutionPreferenceChange && (
        <label htmlFor="substitution-preference">
          If an item is unavailable
          <select
            id="substitution-preference"
            value={substitutionPreference}
            onChange={(event) =>
              onSubstitutionPreferenceChange(event.target.value)
            }
          >
            <option value="ask_customer">Ask me before substituting</option>
            <option value="allow">Allow a suitable substitute</option>
            <option value="reject">Do not substitute</option>
          </select>
        </label>
      )}
      {checkout ? (
        <button
          className="checkout-button"
          type="button"
          onClick={onCheckout}
          disabled={loading}
        >
          {loading ? (
            <>
              <Loader2 className="spin" size={16} /> Placing order...
            </>
          ) : (
            <>
              Place order <ArrowRight size={15} />
            </>
          )}
        </button>
      ) : (
        <button
          className="checkout-button"
          type="button"
          onClick={() => navigate("/checkout")}
        >
          Continue to checkout <ArrowRight size={15} />
        </button>
      )}
      <button
        className="secondary-action cart-continue"
        type="button"
        onClick={() => navigate("/menu")}
      >
        Continue shopping
      </button>
    </aside>
  );
}

export function CheckoutPage({
  cart,
  subtotal,
  placing,
  cartUpdating = false,
  cartLoading = false,
  error,
  onPlaceOrder,
  navigate,
  storageKey = "food_agent_delivery_address",
  couponCode,
  couponPreview,
  couponError,
  onApplyCoupon,
  onRemoveCoupon,
  loyaltyPoints,
  loyaltyError,
  onApplyLoyaltyPoints,
  onRemoveLoyaltyPoints,
}) {
  const emptyAddress = {
    recipient_name: "",
    phone: "",
    house_building: "",
    street_locality: "",
    landmark: "",
    city: "",
    state: "",
    postal_code: "",
    delivery_instructions: "",
  };
  const [address, setAddress] = useState(() => {
    try {
      return {
        ...emptyAddress,
        ...JSON.parse(sessionStorage.getItem(storageKey) || "{}"),
      };
    } catch {
      return emptyAddress;
    }
  });
  const [fieldErrors, setFieldErrors] = useState({});
  const [paymentMethod, setPaymentMethod] = useState("cash_on_delivery");
  const [substitutionPreference, setSubstitutionPreference] =
    useState("ask_customer");
  const fields = [
    ["recipient_name", "Recipient name", "text", true],
    ["phone", "Mobile number", "tel", true],
    ["house_building", "House / building", "text", true],
    ["street_locality", "Street / locality", "text", true],
    ["landmark", "Landmark (optional)", "text", false],
    ["city", "City", "text", true],
    ["state", "State", "text", true],
    ["postal_code", "PIN code", "text", true],
  ];
  function updateAddress(field, value) {
    const next = { ...address, [field]: value };
    setAddress(next);
    sessionStorage.setItem(storageKey, JSON.stringify(next));
    setFieldErrors((current) => ({ ...current, [field]: undefined }));
  }
  function submitOrder() {
    const errors = {};
    for (const [field, label, , required] of fields) {
      const value = address[field].trim();
      if (required && !value) errors[field] = `${label} is required.`;
      if (
        value.length >
        {
          recipient_name: 100,
          phone: 20,
          house_building: 100,
          street_locality: 200,
          landmark: 150,
          city: 100,
          state: 100,
          postal_code: 6,
        }[field]
      )
        errors[field] = `${label} is too long.`;
    }
    const phone = address.phone.replace(/[\s()-]/g, "");
    const digits = phone.startsWith("+91")
      ? phone.slice(3)
      : phone.startsWith("91") && phone.length === 12
        ? phone.slice(2)
        : phone;
    if (phone && !/^[6-9]\d{9}$/.test(digits))
      errors.phone = "Enter a valid 10-digit Indian mobile number.";
    if (address.postal_code && !/^[1-9]\d{5}$/.test(address.postal_code.trim()))
      errors.postal_code = "Enter a valid 6-digit Indian PIN code.";
    if (address.delivery_instructions.length > 500)
      errors.delivery_instructions =
        "Instructions must be 500 characters or fewer.";
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    const normalizedPhone = `+91${digits}`;
    const normalized = Object.fromEntries(
      Object.entries(address).map(([key, value]) => [
        key,
        value.trim() || null,
      ]),
    );
    normalized.phone = normalizedPhone;
    normalized.postal_code = address.postal_code.trim();
    onPlaceOrder({
      ...normalized,
      substitution_preference: substitutionPreference,
    }, paymentMethod);
  }
  return (
    <section className="checkout-page">
      <PageHeading kicker="CHECKOUT" title="Review your order">
        Add delivery details, then review before placing your order.
      </PageHeading>
      {error && (
        <div className="page-error" role="alert">
          {error}
        </div>
      )}
      {cart.length ? (
        <div className="checkout-layout">
          <div className="checkout-review">
            <div className="checkout-info-card">
              <CreditCard size={18} />
              <div>
                <strong>Choose how to pay</strong>
                <label className="checkout-payment-choice">
                  <input type="radio" name="payment-method" value="cash_on_delivery" checked={paymentMethod === "cash_on_delivery"} onChange={() => setPaymentMethod("cash_on_delivery")} /> Cash on delivery
                </label>
                <label className="checkout-payment-choice">
                  <input type="radio" name="payment-method" value="online" checked={paymentMethod === "online"} onChange={() => setPaymentMethod("online")} /> Secure online payment
                </label>
              </div>
            </div>
            <h2>Delivery details</h2>
            <form
              className="delivery-address-form"
              onSubmit={(event) => {
                event.preventDefault();
                submitOrder();
              }}
            >
              {fields.map(([field, label, type, required]) => (
                <label
                  className={fieldErrors[field] ? "has-error" : ""}
                  key={field}
                  htmlFor={`delivery-${field}`}
                >
                  {label}
                  {required && <span aria-hidden="true"> *</span>}
                  <input
                    id={`delivery-${field}`}
                    name={field}
                    type={type}
                    value={address[field]}
                    maxLength={
                      {
                        recipient_name: 100,
                        phone: 20,
                        house_building: 100,
                        street_locality: 200,
                        landmark: 150,
                        city: 100,
                        state: 100,
                        postal_code: 6,
                      }[field]
                    }
                    autoComplete={
                      {
                        recipient_name: "name",
                        phone: "tel",
                        house_building: "address-line1",
                        street_locality: "address-line2",
                        city: "address-level2",
                        state: "address-level1",
                        postal_code: "postal-code",
                      }[field]
                    }
                    onChange={(event) =>
                      updateAddress(field, event.target.value)
                    }
                    aria-invalid={Boolean(fieldErrors[field])}
                    aria-describedby={
                      fieldErrors[field] ? `delivery-${field}-error` : undefined
                    }
                  />
                  {fieldErrors[field] && (
                    <small id={`delivery-${field}-error`} role="alert">
                      {fieldErrors[field]}
                    </small>
                  )}
                </label>
              ))}
              <label
                className={fieldErrors.delivery_instructions ? "has-error" : ""}
                htmlFor="delivery-instructions"
              >
                Delivery instructions (optional)
                <textarea
                  id="delivery-instructions"
                  name="delivery_instructions"
                  rows="3"
                  maxLength={500}
                  value={address.delivery_instructions}
                  onChange={(event) =>
                    updateAddress("delivery_instructions", event.target.value)
                  }
                />
                {fieldErrors.delivery_instructions && (
                  <small role="alert">
                    {fieldErrors.delivery_instructions}
                  </small>
                )}
              </label>
            </form>
            {address.recipient_name.trim() && (
              <section
                className="checkout-address-review"
                aria-label="Delivery address review"
              >
                <strong>Delivering to {address.recipient_name.trim()}</strong>
                <span>
                  {[
                    address.house_building,
                    address.street_locality,
                    address.landmark,
                    address.city,
                    address.state,
                    address.postal_code,
                  ]
                    .map((value) => value.trim())
                    .filter(Boolean)
                    .join(", ")}
                </span>
                <span>{address.phone.trim()}</span>
                {address.delivery_instructions.trim() && (
                  <span>
                    Instructions: {address.delivery_instructions.trim()}
                  </span>
                )}
              </section>
            )}
            <h2>Order items</h2>
            {cart.map((item) => (
              <div className="checkout-line" key={item.id}>
                <span>
                  {item.quantity} × {item.title}
                  {item.variation?.name && item.variation.name !== "no_variant"
                    ? ` · ${item.variation.name}`
                    : ""}
                </span>
                <strong>
                  {formatCurrency(
                    Number(item.base_price) * Number(item.quantity),
                  )}
                </strong>
              </div>
            ))}
            <CouponOffersPanel
              couponCode={couponCode}
              couponPreview={couponPreview}
              couponError={couponError}
              onApply={onApplyCoupon}
              onRemove={onRemoveCoupon}
            />
            <LoyaltyPanel
              redemptionPoints={loyaltyPoints}
              redemptionError={loyaltyError}
              onApplyRedemption={onApplyLoyaltyPoints}
              onRemoveRedemption={onRemoveLoyaltyPoints}
              allowRedemption
            />
            <button
              className="back-link"
              type="button"
              onClick={() => navigate("/cart")}
            >
              <ArrowLeft size={15} /> Edit cart
            </button>
          </div>
          <CartSummary
            subtotal={subtotal}
            checkout
            onCheckout={submitOrder}
            loading={placing || cartUpdating}
            priceBreakdown={couponPreview?.price_breakdown}
            substitutionPreference={substitutionPreference}
            onSubstitutionPreferenceChange={setSubstitutionPreference}
          />
        </div>
      ) : cartLoading ? (
        <div className="menu-state" role="status">
          <Loader2 className="spin" size={20} />
          Loading your saved cart…
        </div>
      ) : (
        <EmptyState title="Your cart is empty" action={() => navigate("/menu")}>
          Add a dish before continuing to checkout.
        </EmptyState>
      )}
    </section>
  );
}

function DeliveryAddressView({ address }) {
  if (!address || typeof address !== "object") return null;
  return (
    <section className="order-delivery-address" aria-label="Delivery address">
      <h3>Delivery address</h3>
      <strong>{address.recipient_name}</strong>
      <span>
        {address.house_building}, {address.street_locality}
      </span>
      {address.landmark && <span>Near {address.landmark}</span>}
      <span>
        {address.city}, {address.state} {address.postal_code}
      </span>
      <span>{address.phone}</span>
      {address.delivery_instructions && (
        <p>Instructions: {address.delivery_instructions}</p>
      )}
    </section>
  );
}

function orderItems(order) {
  if (!Array.isArray(order?.items)) return [];
  return order.items;
}

export function OrderStatus({ status }) {
  const normalized = String(status || "").toLowerCase();
  const cancelled = normalized === "cancelled" || normalized === "canceled";
  return (
    <span className={`order-status-badge${cancelled ? " is-cancelled" : ""}`}>
      <span />
      {status || "Status unavailable"}
    </span>
  );
}

export function OrderCard({
  order,
  navigate,
  onReorder,
  onCancel,
  cancelling,
}) {
  return (
    <article className="order-card">
      <div className="order-card-top">
        <div>
          <p className="eyebrow">ORDER</p>
          <button
            className="order-id-link"
            type="button"
            onClick={() =>
              navigate(`/orders/${encodeURIComponent(order.order_id)}`)
            }
          >
            {order.order_id}
            <ChevronRight size={15} />
          </button>
        </div>
        <OrderStatus status={order.status} />
      </div>
      <div className="order-card-items">
        {orderItems(order)
          .slice(0, 3)
          .map((item, index) => (
            <span key={`${item.item_id || item.title || "item"}-${index}`}>
              {item.title || item.item_title || item.name || "Menu item"}
              {item.quantity ? ` × ${item.quantity}` : ""}
            </span>
          ))}
      </div>
      {order.delivery_address && (
        <p className="order-address-summary">
          Delivering to {order.delivery_address.recipient_name} ·{" "}
          {order.delivery_address.city}
        </p>
      )}
      <div className="order-card-meta">
        <span>
          <Clock3 size={13} />
          {order.created_at
            ? new Date(order.created_at).toLocaleString()
            : "Date unavailable"}
        </span>
        <strong>{formatCurrency(order.final_total ?? order.subtotal)}</strong>
      </div>
      <div className="order-card-actions">
        <button
          className="secondary-action"
          type="button"
          onClick={() =>
            navigate(`/orders/${encodeURIComponent(order.order_id)}`)
          }
        >
          View details
        </button>
        <button
          className="text-action"
          type="button"
          onClick={() => onReorder(order.order_id)}
        >
          Reorder with FoodAI
        </button>
        {String(order.status).toLowerCase() === "confirmed" && (
          <button
            className="cancel-order"
            type="button"
            disabled={cancelling}
            onClick={() => onCancel(order)}
          >
            {cancelling ? "Cancelling..." : "Cancel order"}
          </button>
        )}
      </div>
    </article>
  );
}

export function OrdersPage({
  navigate,
  onReorder,
  onCancel,
  cancellingId,
  actionError = "",
}) {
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
      setOrders(
        Array.isArray(data)
          ? data
          : Array.isArray(data?.orders)
            ? data.orders
            : [],
      );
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
        if (active)
          setOrders(
            Array.isArray(data)
              ? data
              : Array.isArray(data?.orders)
                ? data.orders
                : [],
          );
      })
      .catch((loadError) => {
        if (active) {
          setOrders([]);
          setError(loadError.message || "Your order history is unavailable.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function cancelFromHistory(order) {
    const cancelled = await onCancel(order);
    if (cancelled)
      setOrders((current) =>
        current.map((entry) =>
          entry.order_id === order.order_id
            ? { ...entry, status: "cancelled" }
            : entry,
        ),
      );
  }

  return (
    <section className="orders-page">
      <PageHeading kicker="YOUR ACCOUNT" title="My orders">
        Your recent orders and their latest available status.
      </PageHeading>
      {actionError && (
        <div className="page-error" role="alert">
          {actionError}
        </div>
      )}
      {error && (
        <div className="page-error" role="alert">
          {error}
          <button type="button" onClick={() => void loadOrders(true)}>
            Try again
          </button>
        </div>
      )}
      {loading ? (
        <div className="menu-state" role="status">
          <Loader2 className="spin" size={20} />
          Loading your orders...
        </div>
      ) : orders.length ? (
        <div className="orders-list">
          {orders.map((order) => (
            <OrderCard
              key={order.order_id}
              order={order}
              navigate={navigate}
              onReorder={onReorder}
              onCancel={cancelFromHistory}
              cancelling={cancellingId === order.order_id}
            />
          ))}
        </div>
      ) : (
        !error && (
          <EmptyState title="No orders yet" action={() => navigate("/menu")}>
            Your completed orders will appear here.
          </EmptyState>
        )
      )}
    </section>
  );
}

function CustomerSubstitutionPanel({ orderId, onOrderRefresh }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const response = await apiRequest(`/api/operations/orders/${encodeURIComponent(orderId)}/substitutions`);
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Substitution proposals are unavailable.");
      setData(body);
    } catch (loadError) {
      setError(loadError.message || "Substitution proposals are unavailable.");
    } finally {
      setLoading(false);
    }
  }, [orderId]);

  useEffect(() => {
    const timer = setTimeout(() => { load().catch(() => {}); }, 0);
    return () => clearTimeout(timer);
  }, [load]);

  async function decide(itemId, approved) {
    setPending(String(itemId));
    setError("");
    try {
      const response = await apiRequest(
        `/api/operations/orders/${encodeURIComponent(orderId)}/substitutions/${itemId}/decision`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json", "Idempotency-Key": `customer-sub:${orderId}:${itemId}:${approved ? "approve" : "reject"}` },
          body: JSON.stringify({ approved }),
        },
      );
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : body.detail?.message || "The substitution decision could not be saved.");
      await load();
      if (onOrderRefresh) await onOrderRefresh();
    } catch (actionError) {
      setError(actionError.message || "The substitution decision could not be saved.");
    } finally {
      setPending("");
    }
  }

  if (loading) return <section className="order-detail-card" aria-label="Substitution proposals"><p role="status">Loading substitution proposals...</p></section>;
  if (error) return <section className="order-detail-card" aria-label="Substitution proposals"><p className="page-error" role="alert">{error}</p><button className="secondary-action" type="button" onClick={() => { setLoading(true); void load(); }}>Try again</button></section>;
  const proposals = Array.isArray(data?.items) ? data.items.filter((item) => item.substitution_status && item.substitution_status !== "none") : [];
  if (!proposals.length) return null;
  return (
    <section className="order-detail-card" aria-label="Substitution proposals">
      <p className="eyebrow">GROCERY SUBSTITUTIONS</p>
      <h2>Review item replacements</h2>
      {proposals.map((item) => {
        const status = item.substitution_status;
        const delta = (Number(item.substitute_unit_price || 0) - Number(item.original_unit_price || item.base_price || 0)) * Number(item.substitute_quantity || item.quantity || 1);
        return <article key={item.order_item_id || item.item_id} className="checkout-line">
          <span><strong>{item.original_title || item.title || "Original item"}</strong> → {item.substitute_title || "Replacement"}<br /><small>{item.substitute_quantity || item.quantity || 1} × {formatCurrency(item.substitute_unit_price || item.base_price || 0)}{item.substitution_expires_at ? ` · Expires ${new Date(item.substitution_expires_at).toLocaleString()}` : ""}</small></span>
          <span>{status === "proposed" ? <><span>{delta >= 0 ? "+" : "−"}{formatCurrency(Math.abs(delta))}</span><div><button className="primary-action" type="button" disabled={pending === String(item.order_item_id)} onClick={() => decide(item.order_item_id, true)}>Approve</button><button className="text-action" type="button" disabled={pending === String(item.order_item_id)} onClick={() => decide(item.order_item_id, false)}>Reject</button></div></> : <strong>{status.replaceAll("_", " ")}</strong>}</span>
        </article>;
      })}
      {error && <p className="page-error" role="alert">{error}</p>}
    </section>
  );
}

export function OrderConfirmationPage({
  order,
  loading,
  error,
  navigate,
  onCancel,
  cancelling,
  actionError = "",
  deliveryTracking = null,
  trackingLoading = false,
  trackingError = "",
  onRefreshTracking,
  onOrderRefresh,
  payment = null,
  paymentLoading = false,
  paymentError = "",
  onStartPayment,
  onTestPayment,
}) {
  if (loading)
    return (
      <div className="menu-state" role="status">
        <Loader2 className="spin" size={20} />
        Loading order details...
      </div>
    );
  if (error || !order)
    return (
      <EmptyState
        title="Order details unavailable"
        action={() => navigate("/orders")}
      >
        {error || "We couldn’t find this order."}
      </EmptyState>
    );
  const cancelled = ["cancelled", "canceled"].includes(
    String(order.status).toLowerCase(),
  );
  const confirmed = String(order.status).toLowerCase() === "confirmed";
  const timeline = Array.isArray(order.timeline) ? order.timeline : [];
  const deliveryStatuses = new Set([
    "assigned_to_delivery",
    "delivery_accepted",
    "picked_up",
    "out_for_delivery",
    "delivered",
  ]);
  const deliveryActive = deliveryStatuses.has(
    String(order.status).toLowerCase(),
  );
  return (
    <section className="order-confirmation">
      <div className="confirmation-mark">
        <CheckCircle2 size={26} />
      </div>
      <p className="eyebrow">ORDER DETAILS</p>
      <h1>
        {cancelled
          ? "This order was cancelled."
          : confirmed
            ? "Thank you for your order."
            : "Order status"}
      </h1>
      <p className="confirmation-copy">
        {cancelled
          ? "The restaurant confirmed cancellation of this order."
          : confirmed
            ? "This order is confirmed and saved in your order history."
            : "Follow the verified fulfilment updates below."}
      </p>
      {actionError && (
        <div className="page-error" role="alert">
          {actionError}
        </div>
      )}
      {order.payment_method === "online" && (
        <section className="order-detail-card" aria-label="Payment status">
          <p className="eyebrow">PAYMENT</p>
          <h2>{String(payment?.payment_status || order.payment_status || "pending").replaceAll("_", " ")}</h2>
          {paymentError && <p className="page-error" role="alert">{paymentError}</p>}
          {payment?.attempts?.length > 0 && <div aria-label="Payment attempt history">{payment.attempts.map((attempt) => <p key={attempt.id}>Attempt {attempt.id}: {attempt.status} · {attempt.amount} {payment.currency}</p>)}</div>}
          {payment?.refunds?.length > 0 && <div aria-label="Refund status"><h3>Refund history</h3>{payment.refunds.map((refund) => <p key={refund.id}>Refund {refund.id}: {refund.status} · {refund.amount} {refund.currency}</p>)}</div>}
          {order.status === "payment_pending" && payment?.payment_status !== "paid" && payment?.provider !== "test" && (
            <button className="primary-action" type="button" onClick={onStartPayment} disabled={paymentLoading}>
              {paymentLoading ? "Preparing payment…" : payment?.attempts?.length ? "Retry payment" : "Pay securely"}
            </button>
          )}
          {payment?.provider === "test" && order.status === "payment_pending" && payment?.payment_status !== "paid" && (
            <button className="secondary-action" type="button" onClick={() => onTestPayment?.(true)} disabled={paymentLoading}>Complete sandbox payment</button>
          )}
        </section>
      )}
      {deliveryActive && (
        <section
          className="order-detail-card delivery-tracking-card"
          aria-label="Delivery tracking"
        >
          <div className="order-card-top">
            <div>
              <p className="eyebrow">DELIVERY TRACKING</p>
              <h2>
                {String(deliveryTracking?.status || order.status).replaceAll(
                  "_",
                  " ",
                )}
              </h2>
            </div>
            <button
              className="secondary-action"
              type="button"
              onClick={onRefreshTracking}
              disabled={trackingLoading}
            >
              {trackingLoading ? "Refreshing…" : "Refresh tracking"}
            </button>
          </div>
          {trackingError && (
            <p className="page-error" role="alert">
              {trackingError}
            </p>
          )}
          {trackingLoading && !deliveryTracking ? (
            <p role="status">Loading the latest delivery update…</p>
          ) : deliveryTracking ? (
            <>
              {deliveryTracking.delivery_partner?.assigned && (
                <p>
                  Delivery partner assigned. Partner identity is hidden for your
                  privacy.
                </p>
              )}
              {deliveryTracking.location ? (
                <p>
                  Latest location: {deliveryTracking.location.latitude},{" "}
                  {deliveryTracking.location.longitude}
                  <br />
                  <small>
                    Updated{" "}
                    {new Date(
                      deliveryTracking.location.recorded_at,
                    ).toLocaleString()}
                  </small>
                </p>
              ) : (
                <p>No location update has been recorded yet.</p>
              )}
              {Array.isArray(deliveryTracking.history) &&
                deliveryTracking.history.length > 0 && (
                  <ol
                    className="order-timeline"
                    aria-label="Delivery status history"
                  >
                    {deliveryTracking.history.map((event, index) => (
                      <li key={`${event.status}-${event.at || index}`}>
                        <span className="order-timeline-marker" />
                        <div>
                          <strong>
                            {String(event.status).replaceAll("_", " ")}
                          </strong>
                          {event.at && (
                            <time dateTime={event.at}>
                              {new Date(event.at).toLocaleString()}
                            </time>
                          )}
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
            </>
          ) : (
            <p>Delivery tracking is not available yet.</p>
          )}
        </section>
      )}
      <article className="order-detail-card">
        <div className="order-card-top">
          <div>
            <small>Order ID</small>
            <strong>{order.order_id}</strong>
          </div>
          <OrderStatus status={order.status} />
        </div>
        <div className="order-detail-meta">
          <span>{order.restaurant_name || "Restaurant"}</span>
          <span>
            {order.created_at
              ? new Date(order.created_at).toLocaleString()
              : ""}
          </span>
        </div>
        {timeline.length > 0 && (
          <section className="order-timeline" aria-label="Order tracking">
            <h2>Order tracking</h2>
            <ol>
              {timeline.map((event, index) => (
                <li key={`${event.status}-${event.at || index}`}>
                  <span className="order-timeline-marker" />
                  <div>
                    <strong>{String(event.status).replaceAll("_", " ")}</strong>
                    {event.at && (
                      <time dateTime={event.at}>
                        {new Date(event.at).toLocaleString()}
                      </time>
                    )}
                    {event.note && <p>{event.note}</p>}
                  </div>
                </li>
              ))}
            </ol>
          </section>
        )}
        <DeliveryAddressView address={order.delivery_address} />
        {orderItems(order).map((item, index) => (
          <div
            className="checkout-line"
            key={`${item.item_id || item.title || "item"}-${index}`}
          >
            <span>
              {item.quantity || 1} ×{" "}
              {item.title || item.item_title || item.name || "Menu item"}
            </span>
            <strong>
              {formatCurrency(
                Number(item.base_price || item.price || 0) *
                  Number(item.quantity || 1),
              )}
            </strong>
          </div>
        ))}
        <div className="cart-total detail-total">
          <span>Item subtotal</span>
          <strong>{formatCurrency(order.subtotal)}</strong>
        </div>
        {Number(order.discount_amount) > 0 && (
          <div className="cart-total detail-total">
            <span>Coupon {order.coupon_code || ""}</span>
            <strong>−{formatCurrency(order.discount_amount)}</strong>
          </div>
        )}
        <div className="cart-total detail-total">
          <span>Order total (before restaurant charges)</span>
          <strong>{formatCurrency(order.final_total ?? order.subtotal)}</strong>
        </div>
        <p className="cart-summary-note">
          This is the item total after the displayed coupon discount. Delivery
          charges and payment are not handled by this checkout.
        </p>
        {confirmed && (
          <button
            className="cancel-order"
            type="button"
            disabled={cancelling}
            onClick={() => onCancel(order)}
          >
            {cancelling ? "Cancelling..." : "Cancel order"}
          </button>
        )}
      </article>
      <CustomerSubstitutionPanel orderId={order.order_id} onOrderRefresh={onOrderRefresh} />
      <div className="confirmation-actions">
        <button
          className="primary-action"
          type="button"
          onClick={() => navigate("/orders")}
        >
          View my orders <ArrowRight size={15} />
        </button>
        <button
          className="secondary-action"
          type="button"
          onClick={() => navigate("/menu")}
        >
          Back to menu
        </button>
      </div>
    </section>
  );
}

export function AssistantPage({
  restaurant,
  messages,
  input,
  setInput,
  sending,
  onSend,
  deliveryAddressRequest,
  deliveryAddressDraft = {},
  deliveryAddressError = "",
  onSaveDeliveryAddress,
  deliveryOrderReview,
  onEditDeliveryAddress,
  onConfirmDeliveryOrder,
  onCancelCheckout,
}) {
  const messagesRef = useRef(null);
  const [addressForm, setAddressForm] = useState({});
  const [addressSaving, setAddressSaving] = useState(false);

  useEffect(() => {
    const container = messagesRef.current;
    if (!container) return;
    const reducedMotion = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    container.scrollTo({
      top: container.scrollHeight,
      behavior: reducedMotion ? "auto" : "smooth",
    });
  }, [messages, sending]);

  const addressFields = [
    ["recipient_name", "Recipient name", true],
    ["phone", "Mobile number", true],
    ["house_building", "House or building", true],
    ["street_locality", "Street or locality", true],
    ["landmark", "Landmark (optional)", false],
    ["city", "City", true],
    ["state", "State", true],
    ["postal_code", "PIN code", true],
    ["delivery_instructions", "Delivery instructions (optional)", false],
  ];
  const requestedFields = deliveryAddressRequest?.missing_fields?.length
    ? addressFields.filter(
        ([key, , required]) =>
          deliveryAddressRequest.missing_fields.includes(key) || !required,
      )
    : addressFields;
  const review = deliveryOrderReview;
  return (
    <section className="assistant-page">
      <PageHeading
        kicker={`FOODAI · ${restaurant.toUpperCase()}`}
        title="What sounds good?"
      >
        Ask about dishes, ingredients, or ideas for your next meal.
      </PageHeading>
      <div className="assistant-workspace">
        <div className="assistant-welcome">
          <span className="ai-avatar">
            <Bot size={21} />
          </span>
          <h2>Your food assistant</h2>
          <p>
            FoodAI can help you explore the restaurant’s menu using your
            conversation and preferences.
          </p>
          <div className="assistant-prompts">
            <button
              type="button"
              onClick={() => onSend(null, "What do you recommend?")}
              disabled={sending}
            >
              What do you recommend?
            </button>
            <button
              type="button"
              onClick={() =>
                onSend(null, "I’m in the mood for something spicy.")
              }
              disabled={sending}
            >
              Something spicy
            </button>
            <button
              type="button"
              onClick={() => onSend(null, "Show me vegetarian options.")}
              disabled={sending}
            >
              Vegetarian options
            </button>
          </div>
        </div>
        <div className="assistant-conversation">
          <div
            ref={messagesRef}
            className="messages assistant-messages"
            aria-live="polite"
            aria-relevant="additions text"
          >
            {messages.map((message, index) => (
              <div
                key={index}
                className={`message ${message.role === "user" ? "user-message" : "ai-message"}`}
              >
                {message.role !== "user" && (
                  <span className="message-avatar">
                    <Bot size={14} />
                  </span>
                )}
                <div className="message-bubble">{message.content}</div>
              </div>
            ))}
            {sending && (
              <div
                className="message ai-message typing"
                role="status"
                aria-label="FoodAI is responding"
              >
                <span className="message-avatar">
                  <Bot size={14} />
                </span>
                <div className="message-bubble typing-dots">
                  <i />
                  <i />
                  <i />
                </div>
              </div>
            )}
          </div>
          {deliveryAddressRequest && (
            <form
              key={`${restaurant}:${deliveryAddressRequest.missing_fields?.join(",") || "all"}`}
              className="chat-address-panel"
              onSubmit={async (event) => {
                event.preventDefault();
                setAddressSaving(true);
                try {
                  await onSaveDeliveryAddress(addressForm);
                } finally {
                  setAddressSaving(false);
                }
              }}
            >
              <h3>Where should we deliver?</h3>
              <p>
                These details stay out of the chat transcript. Required fields
                are marked.
              </p>
              <div className="chat-address-grid">
                {requestedFields.map(([key, label, required]) => (
                  <label key={key}>
                    {label}
                    {key === "delivery_instructions" ? (
                      <textarea
                        value={
                          addressForm[key] ?? deliveryAddressDraft[key] ?? ""
                        }
                        maxLength={500}
                        onChange={(event) =>
                          setAddressForm((old) => ({
                            ...old,
                            [key]: event.target.value,
                          }))
                        }
                      />
                    ) : (
                      <input
                        value={
                          addressForm[key] ?? deliveryAddressDraft[key] ?? ""
                        }
                        required={required}
                        maxLength={key === "street_locality" ? 200 : 100}
                        inputMode={
                          key === "phone" || key === "postal_code"
                            ? "numeric"
                            : undefined
                        }
                        autoComplete={
                          key === "recipient_name"
                            ? "name"
                            : key === "phone"
                              ? "tel"
                              : "off"
                        }
                        onChange={(event) =>
                          setAddressForm((old) => ({
                            ...old,
                            [key]: event.target.value,
                          }))
                        }
                      />
                    )}
                  </label>
                ))}
              </div>
              {deliveryAddressError && (
                <p className="chat-address-error" role="alert">
                  {typeof deliveryAddressError === "string"
                    ? deliveryAddressError
                    : "Review the delivery details and try again."}
                </p>
              )}
              <div className="chat-review-actions">
                <button
                  className="secondary-action"
                  type="button"
                  onClick={onCancelCheckout}
                  disabled={sending}
                >
                  Cancel checkout
                </button>
                <button
                  className="primary-action"
                  type="submit"
                  disabled={addressSaving || sending}
                >
                  {addressSaving ? "Saving…" : "Save delivery details"}
                </button>
              </div>
            </form>
          )}
          {review && (
            <section className="chat-order-review" aria-label="Order review">
              <p className="eyebrow">REVIEW BEFORE ORDERING</p>
              <h3>{review.restaurant_name}</h3>
              <ul>
                {(review.items || []).map((item, index) => (
                  <li key={`${item.item_id}-${index}`}>
                    <span>
                      {item.quantity} × {item.title}
                      {item.variation?.name ? ` · ${item.variation.name}` : ""}
                    </span>
                    <strong>
                      {formatCurrency(
                        Number(item.base_price) * Number(item.quantity),
                      )}
                    </strong>
                  </li>
                ))}
              </ul>
              <p className="chat-review-total">
                <span>Item subtotal</span>
                <strong>{formatCurrency(review.subtotal)}</strong>
              </p>
              <div className="chat-review-address">
                <strong>
                  Deliver to {review.delivery_address?.recipient_name}
                </strong>
                <span>
                  {[
                    review.delivery_address?.house_building,
                    review.delivery_address?.street_locality,
                    review.delivery_address?.landmark,
                    review.delivery_address?.city,
                    review.delivery_address?.state,
                    review.delivery_address?.postal_code,
                  ]
                    .filter(Boolean)
                    .join(", ")}
                </span>
                <span>{review.delivery_address?.phone}</span>
                {review.delivery_address?.delivery_instructions && (
                  <span>{review.delivery_address.delivery_instructions}</span>
                )}
              </div>
              <p className="chat-review-confirmation">
                Your order will be placed only after you confirm below.
              </p>
              <div className="chat-review-actions">
                <button
                  className="secondary-action"
                  type="button"
                  onClick={onCancelCheckout}
                  disabled={sending}
                >
                  Cancel checkout
                </button>
                <button
                  className="secondary-action"
                  type="button"
                  onClick={() => {
                    setAddressForm(review.delivery_address || {});
                    onEditDeliveryAddress();
                  }}
                  disabled={sending}
                >
                  Edit delivery details
                </button>
                <button
                  className="primary-action"
                  type="button"
                  onClick={onConfirmDeliveryOrder}
                  disabled={sending}
                >
                  {sending ? "Confirming…" : "Confirm and place order"}
                </button>
              </div>
            </section>
          )}
          <form className="chat-input assistant-chat-input" onSubmit={onSend}>
            <label className="visually-hidden" htmlFor="assistant-message">
              Message FoodAI
            </label>
            <input
              id="assistant-message"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder="Ask me what you’d like..."
              disabled={sending}
            />
            <button
              type="submit"
              disabled={!input.trim() || sending}
              aria-label="Send message"
            >
              {sending ? (
                <Loader2 className="spin" size={17} />
              ) : (
                <Send size={17} />
              )}
            </button>
          </form>
        </div>
      </div>
    </section>
  );
}

export function ProfilePage({ user, onSignOut }) {
  const [preferences, setPreferences] = useState({});
  const [savedPreferences, setSavedPreferences] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [loadError, setLoadError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);

  const fields = [
    ["cuisine_preference", "Cuisine preference", "e.g. South Indian, Thai"],
    ["spice_level", "Spice level", "e.g. mild, medium, hot"],
    ["dietary_preference", "Dietary preference", "e.g. vegetarian, vegan"],
    ["meal_preference", "Meal preference", "e.g. lunch, dinner"],
    ["notes", "Other notes", "Anything else you would like FoodAI to remember"],
  ];

  useEffect(() => {
    let active = true;
    apiRequest("/api/preferences")
      .then(async (response) => {
        if (!response.ok) throw new Error("Saved preferences are unavailable.");
        const data = await response.json();
        if (active) {
          const current = data.preferences || {};
          setPreferences(current);
          setSavedPreferences(current);
        }
      })
      .catch((error) => {
        if (active)
          setLoadError(
            error.message || "Your saved preferences could not be loaded.",
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [loadAttempt]);

  function retryLoadPreferences() {
    setLoading(true);
    setLoadError("");
    setLoadAttempt((attempt) => attempt + 1);
  }

  async function savePreferences(event) {
    event.preventDefault();
    setSaving(true);
    setMessage("");
    try {
      const payload = Object.fromEntries(
        fields
          .map(([key]) => [key, String(preferences?.[key] || "").trim()])
          .filter(([, value]) => value),
      );
      const response = await apiRequest("/api/preferences", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok)
        throw new Error(
          typeof data.detail === "string"
            ? data.detail
            : "Preferences could not be saved.",
        );
      const persisted = data.preferences || {};
      setPreferences(persisted);
      setSavedPreferences(persisted);
      setMessage("Your preferences were saved to your account.");
    } catch (error) {
      setMessage(error.message || "Preferences could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  const savedEntries = fields.filter(([key]) =>
    String(savedPreferences?.[key] || "").trim(),
  );

  return (
    <section className="profile-page">
      <PageHeading kicker="YOUR ACCOUNT" title="Profile and preferences">
        Your account details and saved food preferences.
      </PageHeading>
      <div className="profile-layout">
        <article className="profile-card">
          <span className="profile-avatar">
            <UserRound size={24} />
          </span>
          <p className="eyebrow">ACCOUNT</p>
          <h2>
            {user?.name ||
              user?.full_name ||
              user?.email ||
              user?.phone ||
              "FoodAI member"}
          </h2>
          {user?.email && <p>{user.email}</p>}
          {user?.phone && <p>{user.phone}</p>}
          <button
            className="cancel-order profile-signout"
            type="button"
            onClick={onSignOut}
          >
            Sign out
          </button>
        </article>
        <div className="preferences-column">
          <LoyaltyPanel />
          <section
            className="preferences-card saved-preferences"
            aria-labelledby="saved-preferences-title"
            aria-live="polite"
          >
            <p className="eyebrow">PERSONALIZATION</p>
            <h2 id="saved-preferences-title">Your saved food preferences</h2>
            {loading ? (
              <div className="menu-state" role="status">
                <Loader2 className="spin" size={18} />
                Loading saved preferences...
              </div>
            ) : loadError ? (
              <div className="preference-load-error" role="alert">
                <p>{loadError}</p>
                <button
                  className="secondary-action"
                  type="button"
                  onClick={retryLoadPreferences}
                >
                  Try again
                </button>
              </div>
            ) : savedEntries.length ? (
              <dl className="saved-preference-list">
                {savedEntries.map(([key, label]) => (
                  <div className="saved-preference-row" key={key}>
                    <dt>{label}</dt>
                    <dd>{savedPreferences[key]}</dd>
                  </div>
                ))}
              </dl>
            ) : (
              <p className="preferences-empty">
                You have not saved any food preferences yet. Add a few below to
                personalize your experience.
              </p>
            )}
          </section>
          <form
            className="preferences-card preferences-editor"
            onSubmit={savePreferences}
          >
            <p className="eyebrow">EDIT YOUR PROFILE</p>
            <h2>Edit preferences</h2>
            {loading ? (
              <div className="menu-state" role="status">
                <Loader2 className="spin" size={18} />
                Preparing your preference form...
              </div>
            ) : (
              fields.map(([key, label, placeholder]) => (
                <label className="preference-field" key={key}>
                  <span>{label}</span>
                  <input
                    value={preferences?.[key] || ""}
                    placeholder={placeholder}
                    onChange={(event) =>
                      setPreferences((current) => ({
                        ...current,
                        [key]: event.target.value,
                      }))
                    }
                  />
                </label>
              ))
            )}
            {message && (
              <p
                className={
                  "profile-message" +
                  (message.startsWith("Your preferences were saved")
                    ? ""
                    : " is-error")
                }
                role={
                  message.startsWith("Your preferences were saved")
                    ? "status"
                    : "alert"
                }
                key={message}
              >
                {message}
              </p>
            )}
            <button
              className="primary-action"
              type="submit"
              disabled={loading || saving || Boolean(loadError)}
            >
              {saving ? "Saving..." : "Save preferences"}
            </button>
          </form>
        </div>
      </div>
    </section>
  );
}
export function AppLoadingState({ text }) {
  return (
    <div className="menu-state" role="status">
      <Loader2 className="spin" size={20} />
      {text}
    </div>
  );
}
