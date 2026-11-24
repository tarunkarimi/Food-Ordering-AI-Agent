import { useCallback, useEffect, useState } from "react";

export function useBrowserRouter() {
  const [path, setPath] = useState(() => window.location.pathname);
  useEffect(() => {
    const handlePopState = () => setPath(window.location.pathname);
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const navigate = useCallback((to, { replace = false } = {}) => {
    const target = new URL(to, window.location.origin);
    if (target.origin !== window.location.origin) return;
    if (replace) window.history.replaceState({}, "", target.pathname + target.search + target.hash);
    else window.history.pushState({}, "", target.pathname + target.search + target.hash);
    setPath(target.pathname);
    window.scrollTo({ top: 0, behavior: "auto" });
  }, []);

  return { path, navigate };
}
