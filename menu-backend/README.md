# Menu backend local setup

The menu backend reads environment variables from the process first, then from
`menu-backend/.env` without overriding process values. For local development,
copy `.env.example` to `.env` and fill in the required values. `.env` files are
ignored by Git.

Order endpoints require both settings below:

- `MENU_SERVICE_API_KEY`: the same private value configured for the AI backend,
  with at least 32 characters. The public menu endpoint does not require it.
- `MENU_DATABASE_URL`: a PostgreSQL URL for the menu-owned order tables. This
  must target a dedicated local or test database, not the AI backend database
  by assumption.
- `MENU_MIGRATION_DATABASE_URL`: required explicit DDL-capable URL for
  controlled schema migrations. Migration commands never fall back to
  `MENU_DATABASE_URL`; production should use a separate migration role where
  available.

If the service key is missing or too short, protected order endpoints return
HTTP 503 with a message naming `MENU_SERVICE_API_KEY`. If the database URL is
missing, order-storage readiness returns HTTP 503 with a message naming
`MENU_DATABASE_URL`. The app never supplies generated or test credentials at
runtime. Docker Compose and deployed services should inject secrets through
their environment/secret manager; those values take precedence over `.env`.

Install and run from this directory:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --port 8000
```

The menu migration is separate from the AI backend migration. Apply it to the
intended menu database as an explicit setup/release step before using persisted
orders. Do not point local migrations or integration tests at a shared or
production database.

The in-memory API tests use an explicit synthetic service key and isolated
repository. PostgreSQL persistence tests are CI-only and require a separately
designated disposable test database.

## Restaurant discovery

`GET /restaurants` returns active catalog entries with offset pagination
(`offset`, `limit`; maximum limit 100). Search (`q`) covers restaurant names,
location text, cuisine, dish titles, menu categories, descriptions, and
available ingredient text. Filters can be combined with `city`, `cuisine`,
`locality`, `delivery=available|unavailable`, `diet=vegetarian|non-vegetarian`,
`menu_price=under-200|200-400|over-400`, and `min_rating` (0–5). Menu price
filters match restaurants with at least one currently available item in the
selected base-price band; diet filters include only explicitly classified,
available menu items.

Sorting accepts `name`, `rating`, `delivery-time`, or `minimum-order`. Missing
ratings and delivery metadata sort after known values and remain null in the
response rather than being inferred. The response includes catalog-wide city,
cuisine, and locality facets with real listing counts, along with available
menu price bounds and explicit vegetarian/non-vegetarian availability.
