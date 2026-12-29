# Where to Eat

Search for a dish in the restaurants of a city. How it works is in [ARCHITECTURE.md](ARCHITECTURE.md), the rules for
changing it are in [AGENTS.md](AGENTS.md).

| Folder | What is inside |
|---|---|
| `backend/` | The API, the jobs and the database migrations: Python |
| `web/` | The website: Next.js and Material UI |
| `postman/` | The requests of the API for Postman |

## Start

You need Docker with Compose. On a Mac: `brew install colima docker docker-compose && colima start`.

Create `.env` in this folder. The AI key is from [OpenRouter](https://openrouter.ai/keys): give it a spending limit,
because the application has none of its own.

```
AI_API_KEY=...
DATABASE_URL=postgresql://postgres:local@127.0.0.1/where_to_eat
```

This starts everything: the website on http://localhost:3000 and the API on http://127.0.0.1:5001/docs.

```bash
docker compose up --build --wait
```

### Without containers, to change the code

You also need [uv](https://docs.astral.sh/uv/) and Node.js, the version of `web/Dockerfile`: `brew install uv node`. Only the database runs
in Docker:

```bash
docker compose up --wait db
```

The API, from `backend/`:

```bash
uv sync
uv run --env-file ../.env uvicorn --factory where_to_eat.entrypoints.http:serve --port 5001 --reload
```

The website, in another terminal, from `web/`:

```bash
npm ci
npm run dev
```

The API and the jobs bring the tables up to date when they start.

Browsers share the location only with `localhost` and HTTPS pages, so sorting by distance does not work on a phone that
opens the site by the computer's IP address.

## Fill the database

From `backend/`. The first two are free, and add restaurants without menus:

```bash
uv run --extra overture --env-file ../.env where-to-eat download-overture places.db
uv run --env-file ../.env where-to-eat import-overture places.db
```

This one reads their menus and costs AI money, about 0.2-0.3 cents per restaurant. Start with a few:

```bash
uv run --env-file ../.env where-to-eat read-menus --city Valencia --limit 20
```

All of them can run again at any time: they only do what is new or due. If Overture has a wrong website, put the right
one in `overture_corrections.csv` and import again.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `DATABASE_URL` | none, required | Postgres 18 |
| `AI_API_KEY` | none | The key at OpenRouter. The API and `read-menus` need it |
| `AI_MODEL` | `mistralai/mistral-5-flash` | The model at OpenRouter |
| `MAX_WORKERS` | `10` | Restaurants that `read-menus` checks at the same time |
| `API_URL` | `http://127.0.0.1:5001` | For the website: the address of the API |

## Statistics

Every search and every run of `import-overture` and `read-menus` is saved, see [ARCHITECTURE.md](ARCHITECTURE.md#statistics). With the database of
Compose:

```bash
docker compose exec db psql -U postgres where_to_eat
```

Searches per day, by how they ended:

```sql
SELECT searched_at::date AS day, result, count(*) FROM searches GROUP BY day, result ORDER BY day DESC, result;
```

Dishes that people often search and don't find:

```sql
SELECT lower(dish) AS dish, count(*) FROM searches WHERE result IN ('weak_only', 'maybe_only', 'nothing')
GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 20;
```

Slow searches, and how much of the time the AI took:

```sql
SELECT searched_at, city, dish, total_ms, attributes->>'ai_ms' AS ai_ms FROM searches
WHERE total_ms > 3000 ORDER BY total_ms DESC LIMIT 20;
```

The last runs of the jobs:

```sql
SELECT started_at, job, total_ms, attributes FROM job_runs ORDER BY started_at DESC LIMIT 10;
```

## Tests

The backend tests start their own Postgres in Docker. The websites and the AI are fake, and any other connection fails.

```bash
cd backend && uv run pytest
```

```bash
cd web && npm test
```

All checks of a pull request are in [ci.yml](.github/workflows/ci.yml).

After a change of the API, the backend tests update `web/openapi.json`. Then run `npm run types` in `web/`, and commit both.

## Release

Publish a [release on GitHub](https://github.com/lizamosk/where-to-eat/releases/new) with a new tag like `v0.1.0`. After all
checks, its images are at `ghcr.io/lizamosk/where-to-eat-api` and `ghcr.io/lizamosk/where-to-eat-web`, with the same tag.

## Data sources

- Restaurants: [Overture Maps](https://overturemaps.org), places theme. Its data comes from Meta, Microsoft, Foursquare
  and [others](https://docs.overturemaps.org/attribution/), under CDLA Permissive 2.0, Apache 2.0 and CC0 1.0. This
  repository does not include it. If you share that data, keep the licences and Foursquare's notice.
- Cities: a selection from [GeoNames](https://www.geonames.org), under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Menus: the restaurants' own websites. Our database is not published.

Is a restaurant yours, and you don't want it here? Open an [issue](https://github.com/lizamosk/where-to-eat/issues) and we
remove it. We also follow `robots.txt`; our name there is `where-to-eat`.

Allergens are partly guessed by AI and can be wrong. With an allergy, always ask the restaurant.

## License

The code is under [AGPL-3.0](LICENSE). If you run a changed version for other people, you must offer them its source code.
