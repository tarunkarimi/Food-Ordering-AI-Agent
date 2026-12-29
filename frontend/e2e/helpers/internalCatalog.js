/**
 * Authorized internal catalog access for disposable fixture E2E only.
 *
 * Customer discovery hides demo/fixture tenants. QA workflows reach those
 * tenants with a valid MENU_SERVICE_API_KEY plus include_internal=true.
 * The service key stays in Playwright/Node process env — it is never written
 * into page JavaScript or localStorage.
 */

function internalCatalogKey() {
  const key = process.env.MENU_SERVICE_API_KEY;
  if (!key || String(key).trim().length < 32) {
    throw new Error(
      "MENU_SERVICE_API_KEY must be present in the Playwright process env for fixture catalog access.",
    );
  }
  return String(key).trim();
}

export function internalCatalogHeaders(extra = {}) {
  return {
    ...extra,
    "X-Menu-Service-Key": internalCatalogKey(),
  };
}

export function withInternalCatalogQuery(url) {
  const parsed = new URL(url, "http://127.0.0.1:8002");
  parsed.searchParams.set("include_internal", "true");
  return parsed.toString();
}

/** Direct menu-backend GET used by live grocery/setup helpers. */
export async function getInternalCatalog(requestContext, pathAndQuery) {
  const target = pathAndQuery.startsWith("http")
    ? pathAndQuery
    : `http://127.0.0.1:8002${pathAndQuery.startsWith("/") ? "" : "/"}${pathAndQuery}`;
  return requestContext.get(withInternalCatalogQuery(target), {
    headers: internalCatalogHeaders(),
  });
}

/**
 * Inject include_internal + service key on browser menu-api traffic so
 * fixture store/detail pages remain usable during authorized E2E flows.
 */
export async function enableInternalCatalogForPage(page) {
  const key = internalCatalogKey();
  await page.route("**/menu-api/**", async (route) => {
    const request = route.request();
    if (request.method() !== "GET") {
      await route.continue();
      return;
    }
    const url = new URL(request.url());
    url.searchParams.set("include_internal", "true");
    const headers = {
      ...request.headers(),
      "x-menu-service-key": key,
    };
    await route.continue({ url: url.toString(), headers });
  });
  await page.route("http://127.0.0.1:8002/**", async (route) => {
    const request = route.request();
    if (request.method() !== "GET") {
      await route.continue();
      return;
    }
    const url = new URL(request.url());
    url.searchParams.set("include_internal", "true");
    const headers = {
      ...request.headers(),
      "x-menu-service-key": key,
    };
    await route.continue({ url: url.toString(), headers });
  });
}
