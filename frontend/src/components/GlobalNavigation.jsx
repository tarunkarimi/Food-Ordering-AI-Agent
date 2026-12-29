import { useEffect, useRef } from "react";
import {
  Bell,
  Bot,
  Bike,
  BriefcaseBusiness,
  ClipboardList,
  Heart,
  Home,
  LifeBuoy,
  LogOut,
  ShoppingBag,
  ShoppingCart,
  ShieldCheck,
  Store,
  Utensils,
  UserRound,
} from "lucide-react";
import AppLink from "./AppLink";

const links = [
  { to: "/", label: "Home", icon: Home },
  { to: "/restaurants", label: "Restaurants", icon: Store },
  { to: "/favorites", label: "Favorites", icon: Heart },
  { to: "/menu", label: "Explore", icon: Utensils },
  { to: "/assistant", label: "FoodAI", icon: Bot },
  { to: "/orders", label: "My Orders", icon: ClipboardList },
  { to: "/notifications", label: "Notifications", icon: Bell },
  { to: "/support", label: "Support", icon: LifeBuoy },
  { to: "/profile", label: "Profile", icon: UserRound },
];

function isActive(path, to) {
  if (to === "/") return path === "/";
  if (to === "/orders") return path === "/orders" || path.startsWith("/orders/");
  if (to === "/menu") return path === "/menu" || path.startsWith("/menu/");
  if (to === "/restaurants") return path === "/restaurants" || path.startsWith("/restaurants/");
  return path === to;
}

export function GlobalNavigation({
  path,
  navigate,
  restaurant,
  cartCount,
  notificationUnread = 0,
  user,
  onSignOut,
}) {
  const userLabel = user?.email || user?.phone || "My account";
  const unreadLabel =
    notificationUnread > 99 ? "99+" : String(Math.max(0, Number(notificationUnread) || 0));
  const roles = Array.isArray(user?.roles) ? user.roles : [];
  const operationsLinks = [
    roles.some((entry) => ["restaurant_partner", "restaurant_owner", "restaurant_manager", "restaurant_menu_editor", "restaurant_analyst"].includes(entry.role))
      ? { to: "/ops/restaurant", label: "Restaurant ops", icon: BriefcaseBusiness }
      : null,
    roles.some((entry) => ["restaurant_partner", "restaurant_owner", "restaurant_manager", "restaurant_menu_editor", "restaurant_analyst"].includes(entry.role))
      ? { to: "/partner", label: "Manage restaurant", icon: Store }
      : null,
    roles.some((entry) => ["restaurant_partner", "restaurant_owner", "restaurant_manager"].includes(entry.role))
      ? { to: "/ops/restaurant/financials", label: "Restaurant earnings", icon: BriefcaseBusiness }
      : null,
    roles.some((entry) => entry.role === "delivery_partner")
      ? { to: "/ops/delivery", label: "Delivery", icon: Bike }
      : null,
    roles.some((entry) => entry.role === "delivery_partner")
      ? { to: "/ops/delivery/financials", label: "Delivery earnings", icon: Bike }
      : null,
    roles.some((entry) => entry.role === "administrator")
      ? { to: "/ops/admin", label: "Admin ops", icon: ShieldCheck }
      : null,
    roles.some((entry) => entry.role === "administrator")
      ? { to: "/ops/admin/campaigns", label: "Campaigns", icon: ShieldCheck }
      : null,
    roles.some((entry) => entry.role === "administrator")
      ? { to: "/ops/admin/financials", label: "Financials", icon: ShieldCheck }
      : null,
  ].filter(Boolean);
  const navigationLinks = [...links, ...operationsLinks];
  const accountMenuRef = useRef(null);

  useEffect(() => {
    const closeOnOutsidePointer = (event) => {
      const menu = accountMenuRef.current;
      if (menu?.open && !menu.contains(event.target)) menu.open = false;
    };
    const closeOnEscape = (event) => {
      if (event.key !== "Escape" || !accountMenuRef.current?.open) return;
      accountMenuRef.current.open = false;
      accountMenuRef.current.querySelector("summary")?.focus();
    };
    document.addEventListener("pointerdown", closeOnOutsidePointer, true);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsidePointer, true);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, []);

  useEffect(() => {
    if (accountMenuRef.current) accountMenuRef.current.open = false;
  }, [path]);

  return (
    <>
      <header className="site-header">
        <AppLink to="/" navigate={navigate} className="site-brand" aria-label="FoodAI home">
          <span className="site-brand-mark"><Utensils size={19} /></span>
          <span><strong>FoodAI</strong><small>Good food, made simple</small></span>
        </AppLink>
        <nav className="desktop-nav" aria-label="Main navigation">
          {navigationLinks.map(({ to, label }) => (
            <AppLink
              key={to}
              to={to}
              navigate={navigate}
              className={isActive(path, to) ? "is-active" : ""}
              aria-current={isActive(path, to) ? "page" : undefined}
              aria-label={
                to === "/notifications" && notificationUnread > 0
                  ? `Notifications, ${unreadLabel} unread`
                  : undefined
              }
            >
              {label}
              {to === "/notifications" && notificationUnread > 0 && (
                <b className="nav-unread-badge">{unreadLabel}</b>
              )}
            </AppLink>
          ))}
        </nav>
        <div className="site-header-actions">
          <span className="header-restaurant" title={restaurant}>{restaurant}</span>
          <AppLink
            to="/cart"
            navigate={navigate}
            className={`header-cart${path === "/cart" ? " is-active" : ""}`}
            aria-label={`Cart, ${cartCount} items`}
            aria-current={path === "/cart" ? "page" : undefined}
          >
            <ShoppingCart size={17} /><span>Cart</span><b key={cartCount} className="cart-count-badge">{cartCount}</b>
          </AppLink>
          <details className="account-menu" ref={accountMenuRef}>
            <summary aria-label="Account menu"><UserRound size={17} /><span>{userLabel}</span></summary>
            <div className="account-menu-popover">
              <small>Signed in as</small>
              <strong>Account options</strong>
              <AppLink to="/profile" navigate={navigate}>Profile and preferences</AppLink>
              <button type="button" onClick={() => { accountMenuRef.current.open = false; onSignOut(); }}><LogOut size={14} /> Sign out</button>
            </div>
          </details>
        </div>
      </header>
      <nav className="mobile-nav" aria-label="Mobile navigation">
        {[
          ...links.slice(0, 4),
          links.find((entry) => entry.to === "/orders"),
          { to: "/cart", label: "Cart", icon: ShoppingBag },
          links.find((entry) => entry.to === "/notifications"),
          links.find((entry) => entry.to === "/support"),
          { to: "/profile", label: "Profile", icon: UserRound },
          ...operationsLinks,
        ].filter(Boolean).map(({ to, label, icon: Icon }) => (
          <AppLink
            key={to}
            to={to}
            navigate={navigate}
            className={isActive(path, to) ? "is-active" : ""}
            aria-current={isActive(path, to) ? "page" : undefined}
            aria-label={
              to === "/cart"
                ? `Cart, ${cartCount} items`
                : to === "/notifications" && notificationUnread > 0
                  ? `Notifications, ${unreadLabel} unread`
                  : label
            }
          >
            <span className="mobile-nav-icon">
              <Icon size={18} />
              {label === "Cart" && cartCount > 0 && (
                <i key={cartCount} className="cart-count-badge">{cartCount}</i>
              )}
              {to === "/notifications" && notificationUnread > 0 && (
                <i className="cart-count-badge nav-unread-badge">{unreadLabel}</i>
              )}
            </span>
            <small>{label}</small>
          </AppLink>
        ))}
      </nav>
    </>
  );
}

export function GlobalFooter({ navigate }) {
  return (
    <footer className="site-footer">
      <AppLink to="/" navigate={navigate} className="footer-brand">FoodAI</AppLink>
      <p>Thoughtful picks, at your pace.</p>
      <nav aria-label="Footer navigation">
        <AppLink to="/menu" navigate={navigate}>Explore menu</AppLink>
        <AppLink to="/assistant" navigate={navigate}>Ask FoodAI</AppLink>
        <AppLink to="/orders" navigate={navigate}>My orders</AppLink>
      </nav>
      <small>Menu and availability are provided by the restaurant.</small>
    </footer>
  );
}
