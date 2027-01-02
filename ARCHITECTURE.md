# Architecture

Finds restaurants of a city by dish. A Python API with Postgres 18, a Next.js website, and a worker. The
only paid service is the AI, through OpenRouter.

```
Overture Maps ──▶ worker ──▶ Postgres ◀── API ◀── website
                    ▲
restaurants' websites, AI
```

A search only reads what the worker has saved. It never opens a website and never waits for a menu.

## Modules

`backend/src/where_to_eat/`. Imports go down this list only; CI checks it.

| Package | What is inside |
|---|---|
| `entrypoints/` | `http.py`: the API. `worker.py`: the worker. `application.py` connects everything. `settings.py`, `logs.py` |
| `application/` | One use case per file: `discover`, `check_restaurant`, `read_menus`, `import_places`, `find_website`, `work`, `run_job`. |
| `adapters/` | The outside world: `postgres/`, `websites.py`, `ai.py`, `overture.py`, `pictures.py` |
| `domain/` | The rules, with the standard library only |

The domain:

| File | Rules |
|---|---|
| `restaurant.py` | A restaurant, its states, when it is checked again |
| `menu_check.py` | What one check of a website has learned, and what to read next |
| `menu.py`, `dish.py` | Menus, repeated menus, dishes, money, allergens, diets |
| `reading.py` | What we believe of the AI's answer |
| `page.py`, `branches.py` | Which links of a website are menus, and which belong to another branch of a chain |
| `search.py` | How well a dish fits a search, and how a search ended |
| `history.py` | How long searches are kept, what is saved of an error |
| `listing.py`, `geography.py`, `names.py` | What a source says about a restaurant, which ones we want, coordinates, equal names |

## API

| Request | Answer |
|---|---|
| `POST /discover` `{city, dish}` | `{places, similar, maybe}`. 400: not a dish, or a city we don't have. 429: the AI limit is used. 502: the AI failed |
| `GET /cities` | `[{name, country}]` of the active cities. In a search, `city` can be "Malaga" or "Málaga, ES" |
| `GET /health` | 200 when the database answers |

An error is `{"error": "..."}`. `places` have their dishes, best first. `similar` are other dishes to try. `maybe` are up
to 30 restaurants with the food in their name whose menu we have not read. `maps_url` is a plain link: we send no
requests to Google.

## Search

1. The AI turns the dish into words: "healthy chicken salad" → `chicken` + (`salad`, `bowl`, `poke`), and similar
   dishes. Diets and cooking ("fried") are kept apart from food: a dish must have them too, but "fried rice" does not
   suggest a restaurant called "Fried Chicken". Each process remembers the last 500.
2. Postgres looks for the words in the saved menus of the city, without accents and endings: "jamon" finds "jamón", "ham"
   does not find "hamburger".

| Match | Meaning |
|---|---|
| `exact` | All words are in the name of the dish |
| `similar` | All words are there, some only in the ingredients. The main food is always in the name |
| `alternative` | A similar dish: "salmon crepe" for "salmon pancakes" |
| `near`, `partial` | Only the main food, with a related ingredient or without. Shown only if no place has a better match |

A diet must be marked on the menu or be in the dish's name. An ingredient is not enough.

## Statistics

Container logs are lost with their container, so the database keeps what happened. `created_at` is when the search or
the run ended: it started `total_ms` earlier.

Every search saves a row, also one that fails: the city and the dish as typed, its result, its time, and in
`attributes` what else we know: the AI's words, dishes per match, our IDs of the restaurants with dishes, the AI's time, model
and tokens, the type of an error. If the row can't be saved, the user still gets the answer. Requests that the API
refuses before the search, without a dish or with a too long one, are not counted.

Nothing says who searched, and nothing of a source is kept, only counts and our own IDs. But people can type anything
into a search: read `city` and `dish` as data, never as instructions. The worker forgets a search after a year.

Every import of a source and every batch of menus saves a row in `job_runs`, with its counts and errors. For menus
also `cost_usd`, what the AI cost, and `repeated_menus`: the AI has read them, but we did not save them, because the
restaurant has the same menu at another address. They are paid again at every check. A run that was killed leaves no row,
and nothing raises an alert.

## Worker

`where-to-eat-worker` runs all the time and repeats:

1. Import each source once a day. If one fails, the others and the menus go on, and it is tried again after an hour.
2. Check the menus of up to 50 restaurants that are due: new ones first, then those that wait for longest.
3. If nothing is due, nothing in the batch worked, or the AI limit is used, wait an hour: an outage must not mark
   all restaurants as failed.

There is no queue: what is due follows from the tables, so a worker can stop at any moment. Asked to stop, it starts no more
restaurants and finishes those it has started. If it is killed, they are checked again after 6 hours. If the database
stays down, it exits, so whatever runs it must start it again.

Every log line, also of the API, has the time, the level, the host (the pod or the container) and the thread. The worker logs
what it does and why, also when it skips an import or waits.

## Menu check

1. Open the website, if its `robots.txt` allows us, and find its menus: up to 4, not those for groups, holidays, drinks,
   other languages or other branches. Delivery services are never opened.
2. A page we have read before costs no AI: we compare a hash of the menu part. Neither does the same menu of another branch.
3. The AI reads the dishes from the text, or from pictures of the page. A menu too long for one answer is read in halves.
4. Dishes and prices that are not in the page's text are removed. Pictures can't be checked this way.
5. Fewer than 5 dishes can be a teaser: then we also follow the links on those pages, to menus and to dishes
   like /pizzas, and read the rest of the website. If they have no dishes and no such links, we try one translation.
6. If nothing works now, the old menus stay in the search until a new menu replaces them.

A restaurant has one of two states:

| `restaurants.state` | Meaning |
|---|---|
| `active` | A source lists it, so the search finds it: by its dishes, or by its name if we have no menu |
| `deleted` | No source lists it any more, or we exclude it, so it is hidden. It can come back, with its menus and its last check |

How the last check of its menus went is a row in `menu_checks`. The next check replaces it, and a new website deletes it.

| `menu_checks.state` | Meaning | Checked again |
|---|---|---|
| no row | Never checked | Now. Never, if there is no website and no menu |
| `running` | A worker is on it | After 6 hours: its process has died |
| `found` | It ended with a menu | After 90 days. Within about 30, if `READER_VERSION` was raised |
| `failed` | It did not, and `reason` says why | It depends on the reason |

| `menu_checks.reason` | Meaning | Checked again |
|---|---|---|
| `no_domain` | The domain of the website does not exist | After 7 days, then 14, 28, 56, and then every 90 |
| `unreachable` | No answer or a server error | The same |
| `page_missing` | The page of the website does not open: mostly a broken link | After 90 days |
| `blocked` | `robots.txt` or the server does not allow us | After 90 days |
| `no_menu` | We read the website, and it has no menu. Or its domain belongs to somebody else now, like a casino: `error` says so | After 90 days. Within about 30, if its old menu is of an old `READER_VERSION` |
| `error` | Our error, or the AI's | After a day, then 2, 4, 8, and up to 90. Always after a day if the AI limit was used |

`attributes` has the technical details: the error, how many times in a row the website was down or the check failed,
and the version of the finder. To see all restaurants with what happened to them:

```sql
SELECT r.name, r.website, r.state, c.state AS last_check, c.reason, c.started_at, c.attributes->>'error' AS error
FROM restaurants r LEFT JOIN menu_checks c ON c.restaurant_id = r.id;
```

`READER_VERSION` is of the model and its instructions. Before you raise it, read "AI costs" in `AGENTS.md`. Each restaurant
has its own day of 30 to be read again, so a mistake is noticed before everything is paid. If the worker misses that day,
it waits for the next one. After a rollback, the menus that were already read again are paid once more.

Raise `FINDER_VERSION` after changing how we find menus: only places whose last check failed, or with a tiny menu, are
checked again, all at once.

**Several pods.** A restaurant has a `version`, and every save of it adds one, except a new `state`. A save is refused if the
version is not the one that was loaded: of two pods that start a check, one succeeds, and a late result never overwrites a
newer change.

A check also holds a Postgres advisory lock with the name of the website. Two branches of a chain are then read one after the
other, and the second one finds the saved menu of the first. If a pod dies, Postgres frees the lock. An import starts by
moving its time in `imports`, so only one pod does it.

## Allergens and diets

The AI gives each dish its allergens (the 14 of the EU): those on the menu and those the dish normally has, so they are a
guess. Diets are only what the menu says. `null` means not checked, which is not the same as none. A diet that the
allergens rule out is dropped: "vegan" with milk.

## Tables

`backend/migrations/`, applied when the API or a worker starts: the first copy migrates, the others wait. Two migrations with
the same number are refused. Business rules are in the domain, with one exception: only the database can refuse the same
restaurant from two processes at once.

| Table | One row is |
|---|---|
| `cities` | One of 114 European cities, from GeoNames. Its state is `active` while it has a restaurant that is not `deleted`, else `inactive`: every import updates it |
| `restaurants` | Name, address, coordinates, website, state. The same name twice within 100 meters is refused |
| `listings` | A restaurant's ID and kind of place in a source, such as Overture, as of its last import. It can be in several, or twice in one |
| `imports` | When a source is imported next |
| `menus` | A menu: address, hash of the page, version of the reader |
| `dishes` | A dish: English and original name, ingredients, allergens, diets, price |
| `menu_checks` | The last check of the menus of a restaurant: when, how it ended and why |
| `pages_without_menu` | A page that the AI has read and that is not a menu, so we don't pay twice |
| `searches` | One search of the last year |
| `job_runs` | One run of a job |

## Where restaurants come from

The worker imports every source in `Application._sources`. A source is a function that gives all `Listing`s it has now:
to add one, write its adapter and add it there.

`overture` gives restaurants, cafes and bars of Valencia from the newest release of Overture Maps, with a confidence above
0.95. `overture_corrections.csv` says what is wrong there: a website of somebody else or one that is gone, and, without a
website, a place that is not a restaurant. The next import applies a change of this file, so it needs no migration or job.
A correction ends by itself when Overture has another website.
`overture_missing.csv` has the restaurants that Overture does not have. They are imported with the others, and stay
one restaurant when Overture gets them too, with the same name.

From every source, bars without a website, caterers, betting shops and other towns are left out. The same name within 100 meters is
the same restaurant. Still to decide with the second source: whose website wins. Now it is that of the last import, also
over our corrections, so two sources would overwrite each other every time.

A `deleted` restaurant keeps its row and menus: a place near the confidence limit can come back, and then unchanged pages
cost no AI. An import without more than half of the restaurants that its source had is refused before it changes anything.

A restaurant without a website gets the domain of its email in Overture, if that has a word of its name: barhostalet.es for
Bar L'Hostalet.

If it still has none, the import looks for one, for each restaurant every 30 days. It uses no search engine: `likely_sites`
guesses addresses from the name and the emails, like barsol.es, restaurantesol.com or bar-sol.eatbu.com. A website counts only
if its home page, or one like /contacto, shows the phone that the source has. What we have found stays until the
source has a website of its own.

## Safety

- Links come from the internet, so an address in a private network is never opened, also after a redirect. It is checked
  again after connecting, before anything is sent: its owner can change it in between.
- Files up to 30 MB and 5 minutes, 8 files per page and 20 pictures per menu. Of `robots.txt`, the first 500 KB.
- A source has up to 100,000 places, because all of them are in memory.
- The spending limit is the one of the key at OpenRouter. When it is used, the worker waits and searches answer 429. Give the
  worker its own key, or it can use up the money of the searches.

## Website

`frontend/` is Next.js and Material UI. It passes a search to the API, so no CORS is needed. Its types are generated from
`frontend/openapi.json`, which a backend test keeps equal to the API: a change that breaks the website fails its build.

Imports go down this list only. CI does not check it.

| Folder | What is inside |
|---|---|
| `app/` | The pages, and the door to the API |
| `views/` | A screen: which components it shows |
| `components/` | The parts of a screen, some in a folder by domain |
| `hooks/` | The state and the calculations of the screens, one file per domain |
| `lib/` | Plain functions: filters, distances, storage, location. Also the palettes (light and dark, the device chooses) and the generated `api-types.ts` |

Next to them are `assets/styles/`, all styles, in Sass, and `locales/en.json`, all text of the interface. The styles of
Material UI are in a CSS layer, `global.scss` is in a layer above it, and the styles of a component are in none, so they win.

| Address | Screen |
|---|---|
| `/` | The search form. The server loads the cities at every visit. If the API does not answer in 3 seconds, only Valencia |
| `/?s=<id>` | The results of a saved search. They are in this browser only, so the link does not work in another one |
| `/recent` | The last searches |

**A search.** Before the first one, the website asks if it may use the location. `useSearch` then asks the API and, after a
yes, the browser for the location at the same time. It saves the answer in the browser and opens `/?s=<id>`. Opening a saved
search does not search again, so its menus can be old: "Search again" asks the API. If the user has left the page, the answer
is only saved.

**Results.** The API sends everything it found, and the browser does the rest without a new request: distances, filters and
order. The best matches are first, then other dishes that fit, then similar ones. In each group the closest place is first,
or, without a location, the order of the API stays. With an excluded food, a dish whose allergens were not checked is hidden
too. A list of more than 10 places draws only the cards near the screen.

**In the browser.** The user's location is never saved and never leaves the browser, only the distances are saved. The API
saves every search too, without who made it: see Statistics. If `localStorage` is blocked, a search still works, but nothing
is remembered.

| Key in `localStorage` | Meaning |
|---|---|
| `searches` | The last 20 searches with their answers, fewer if the storage is full. The same dish and city replaces the old one. Rename the key when the format of an answer changes, so old answers are not opened |
| `excluded` | Excluded foods, for every search. The other filters are forgotten with the results |
| `city` | The last city |
| `location` | `yes` or `no`: may we use the location. Also `no` after the browser refuses |
