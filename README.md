# Where to Eat

Search dishes in restaurants of a city.

## Start

1. Add both keys to `.env`:

   ```
   GOOGLE_MAPS_API_KEY=...
   AI_API_KEY=...
   ```

   Create the OpenRouter key at https://openrouter.ai/keys. The default model is `mistralai/mistral-5-flash`.
   You can set `AI_MODEL` (and the matching price variables) to another model, such as a free one if your
   OpenRouter account allows free models.

2. Install the libraries, once. You need Python 3.12 or newer:

   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```

3. Install Postgres 18 with Homebrew, make the database and its tables, once:

   ```bash
   brew install postgresql@18
   brew services start postgresql@18
   /opt/homebrew/opt/postgresql@18/bin/createdb where_to_eat
   .venv/bin/flask init-db
   ```

   The app uses `postgresql:///where_to_eat`. For another database, set `DATABASE_URL`.

## Run the server

In a terminal, from the project folder:

```bash
.venv/bin/flask run
```

The server is ready when you see `Running on http://127.0.0.1:5001`. Stop it with **Ctrl+C**.
`.flaskenv` tells Flask where the app is (`server/app.py`) and which port to use (5001).
After you change `.env` or the code, stop and start the server again.

**In PyCharm:** Run → Edit Configurations → **+** → **Flask server**.
Set **Target** to `server/app.py`, **Additional options** to `--port 5001`,
and **Working directory** to the project folder. Then press Run.

## Run the website

You need Node.js 20.9 or newer. Install the libraries, once:

```bash
npm --prefix web install
```

Keep the server above running, and in a second terminal:

```bash
npm --prefix web run dev
```

Open http://localhost:3000. Browsers share the location only with `localhost` and HTTPS pages, so on a phone
that opens the site by the Mac's IP address, search works but sorting by distance does not.

## Folders

| Folder | What is inside |
|---|---|
| `server/` | The app: endpoints, Google, menus, database tables |
| `web/` | The website: Next.js and Material UI |
| `tests/` | Tests with fake Google and AI, no real requests |
| `postman/` | Postman collection and environment |

## Test in Postman

Import both JSON files from `postman/`, then choose the environment **Where to Eat (local)**.

| Request | What it does |
|---|---|
| `POST /discover` | Starts a search for up to 10 places in a city and their matching dishes (202), or returns an answer at once (200): saved in the last 7 days, or from 5 or more saved places. `"more": true` also asks Google then |
| `GET /cities` | The cities we can search. Another city is a 400 |
| `GET /discover/<id>` | The answer so far. Send it every few seconds until `state` is `done` or `failed`. The POST saves the id for you |

`id` of a place is our restaurant's ID, or Google's if we don't have the restaurant.
`match` is `exact` when your words are in the dish name, and `similar` for close dishes.
`alternative` is a similar dish with your main ingredient ("salmon crepe" for "salmon pancakes"). If no place has an
`exact` or `similar` dish, you also get dishes with only the main food. For "berry tiramisu": first other fruit
tiramisu (`near`), then any tiramisu (`partial`).

## Read menus again

```bash
.venv/bin/flask refresh
```

It reads the saved menus that were checked over 90 days ago or were read by an earlier version, and deletes the saved answers. It costs AI money.
After changing the model (`AI_MODEL`) or the reader instructions, raise `MENU_VERSION` in `server/menus.py`, then run
it: it reads all menus again, also the unchanged ones. It uses the restaurant's website, never the paid web search.

## Restaurants from Overture

Download them to `server/overture.db`. For now only Valencia:

```bash
.venv/bin/python -m pip install overturemaps
```

```bash
.venv/bin/python server/overture_places.py
```

Then copy them to the database:

```bash
.venv/bin/flask import-overture
```

It is free: no Google, no AI. It adds the restaurants without menus, and new websites of those we have, and removes those that are gone. Running it again adds nothing twice.

If Overture has a wrong website, put the right one in `server/websites.csv` with the Overture ID, or leave it empty if
you don't know it. The next import uses it, and deletes the menus from the wrong one.

Then read their menus. This costs AI money, about 0.2-0.3 cents per restaurant. Start with a few:

```bash
.venv/bin/flask read-menus Valencia --limit 20
```

It never asks Google. It skips bars, delivery and catering (`SKIPPED_TYPES` in `server/overture.py`), and stops when
the AI limit at OpenRouter is used. Run it again to go on: new restaurants first, then those
that failed or whose website did not work. Places
without a menu are tried again after 90 days. To try them all now, after improving how we find menus, raise
`CHECK_VERSION` in `server/menus.py` first. That also reads again restaurants with fewer than 5 dishes, but not those
with a bigger menu.

## Move the data of December 2026

Once, for a database made before the `cities` table. Make a backup first (`pg_dump -Fc`).

```bash
.venv/bin/flask move-data
```

The old tables stay in the schema `old`. An error changes nothing.

Then run `flask import-overture`, and merge two restaurants that Overture has under another name:

```bash
.venv/bin/flask merge ChIJiZy0VmJPYA0RV0ouLRzFkno fbe52184-ea4b-4080-847f-5ecaf102db41
```

```bash
.venv/bin/flask merge ChIJK_HPca1JYA0R1xTKKbUGtmg 0925b3bd-5c2a-4953-8950-3785c5480709
```

## Cloud settings

The search goes on after the response is sent, in the Flask process: the hosting must keep it running.

All settings can come from environment variables; real environment variables override `.env`.

| Variable | Default | What it does |
|---|---|---|
| `AI_MODEL` | `mistralai/mistral-5-flash` | OpenRouter model ID |
| `AI_PRICE_IN_PER_M` | `0.21` | USD per million input tokens. Used only if OpenRouter does not report the cost |
| `AI_PRICE_OUT_PER_M` | `0.60` | USD per million output tokens, the same |
| `AI_PRICE_WEB_SEARCH_USD` | `0.007` | USD for one web search |
| `AI_CONCURRENCY` | `10` | Maximum AI calls at once per app process. Lower it for a local model or a free tier |
| `DATABASE_URL` | `postgresql:///where_to_eat` | Postgres database |
| `WEB_SEARCHES` | `2` | Web searches per search |
| `MAX_WORKERS` | `10` | Parallel place checks per search |
| `API_URL` | `http://127.0.0.1:5001` | For the website: address of the Flask server |

The app is safe for several users, also with several server processes on one database.
The monthly limits are in the database. AI calls share one concurrency limit per process.

## Tests

The tests start their own empty Postgres 18 in Docker and remove it at the end. Google, the AI and the restaurants'
websites are fake, and any connection outside this computer is an error. On a Mac, install Docker once:

```bash
brew install colima docker
colima start
```

```bash
.venv/bin/python -m pytest -q
```

```bash
npm --prefix web test
```

## Data sources

- Restaurants: [Overture Maps](https://overturemaps.org), places theme. Its data comes from Meta, Microsoft, Foursquare
  and [others](https://docs.overturemaps.org/attribution/), under CDLA Permissive 2.0, Apache 2.0 and CC0 1.0. This
  repository does not include it: `server/overture_places.py` downloads it. If you share that data, keep the licences
  and Foursquare's notice.
- Cities: `server/cities.csv` is a selection from [GeoNames](https://www.geonames.org), under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Menus: the restaurants' own websites. Our database is not published.

Is a restaurant yours, and you don't want it here? Open an [issue](https://github.com/lizamosk/where-to-eat/issues) and we
remove it. We also follow `robots.txt`; our name there is `where-to-eat`.

Allergens are partly guessed by AI and can be wrong. With an allergy, always ask the restaurant.

## License

The code is under [AGPL-3.0](LICENSE). If you run a changed version for other people, you must offer them its source code.
