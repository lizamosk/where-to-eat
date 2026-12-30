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
| `application/` | One use case per file: `discover`, `check_menus`, `read_menus`, `import_places`, `work`, `run_job`. |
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
| `GET /cities` | `[{name, country}]`. In a search, `city` can be "Malaga" or "Málaga, ES" |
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

Every import of a source and every batch of menus saves a row in `job_runs`, with its counts and errors. A run that was
killed leaves none, and nothing raises an alert.

## Worker

`where-to-eat-worker` runs all the time and repeats:

1. Import each source once a day. If one fails, the others and the menus go on, and it is tried again after an hour.
2. Check the menus of up to 50 restaurants that are due: new ones first, then those that wait for longest.
3. If nothing is due, or nothing in the batch worked, wait an hour: an outage must not mark all restaurants as failed.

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
5. Fewer than 5 dishes can be a teaser: then we also follow the links on those pages, and the rest of the website.
6. If nothing works now, the old menus stay. But if the website is down, gone or blocks us, the state is `failed`.

| State | Meaning | Checked again |
|---|---|---|
| `new` | Its website was never checked: a new restaurant, or a new website | Now |
| `checking` | A check is running | After 6 hours: its process has died |
| `ready` | It has a menu | After 90 days. After 7, if `READER_VERSION` was raised |
| `failed` | The last check found no menu. `state_reason` says why | It depends on the reason |
| `deleted` | No source lists it any more, `state_reason` is `not_listed` | When it is listed again: then it is `new` |

| Reason | Meaning | Checked again |
|---|---|---|
| `no_menu` | The website works, but has no menu | After 90 days, or when `FINDER_VERSION` is raised |
| `blocked` | `robots.txt` does not allow us | The same |
| `website_gone` | No domain in two checks | The same, or with a new website |
| `unreachable` | No answer or a server error | After 7 days |
| `error` | Our error, or the AI's | After a day |

Only `deleted` hides the dishes. In any other state those we have stay in the search until a new menu replaces them.

Raise `READER_VERSION` after changing the model or its instructions: every menu is read again, which costs money. Raise
`FINDER_VERSION` after changing how we find menus: only places without a menu, or with a tiny one, are checked again.

**Several pods.** A check starts by changing the state to `checking`, only if it is still the one that was seen when the
restaurant was chosen: of two pods, one succeeds. In the same way, the result is saved only if the restaurant is still in
this check, so a late one never overwrites a newer change. A check also holds a Postgres advisory lock with the name of the
website. Two branches of a chain are then read one after the other, and the second one finds the saved menu of the first. If
a pod dies, Postgres frees the lock. An import starts by moving its time in `imports`, so only one pod does it.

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
| `cities` | One of 114 European cities, from GeoNames |
| `restaurants` | Name, address, coordinates, website, state and its reason. The same name twice within 100 meters is refused |
| `listings` | A restaurant's ID and kind of place in a source, such as Overture, as of its last import. It can be in several, or twice in one |
| `imports` | When a source is imported next |
| `menus` | A menu: address, hash of the page, version of the reader |
| `dishes` | A dish: English and original name, ingredients, allergens, diets, price |
| `pages_without_menu` | A page that the AI has read and that is not a menu, so we don't pay twice |
| `searches` | One search of the last year |
| `job_runs` | One run of a job |

## Where restaurants come from

The worker imports every source in `Application._sources`. A source is a function that gives all `Listing`s it has now:
to add one, write its adapter and add it there.

`overture` gives restaurants, cafes and bars of Valencia from the newest release of Overture Maps, with a confidence above
0.95. Our corrections of wrong websites are in `overture_corrections.csv`, and they win.

From every source, bars without a website, betting shops and other towns are left out. The same name within 100 meters is
the same restaurant. Still to decide with the second source: whose website wins. Now it is that of the last import, also
over our corrections, so two sources would overwrite each other every time.

A `deleted` restaurant keeps its row and menus: a place near the confidence limit can come back, and then unchanged pages
cost no AI. An import without more than half of the restaurants that its source had is refused before it changes anything.

A restaurant without a website has no menu: we don't search the web for it.

## Safety

- Links come from the internet, so an address in a private network is never opened, also after a redirect. It is checked
  again after connecting, before anything is sent: its owner can change it in between.
- Files up to 30 MB and 5 minutes, 8 files per page and 20 pictures per menu. Of `robots.txt`, the first 500 KB.
- A source has up to 100,000 places, because all of them are in memory.
- The spending limit is the one of the key at OpenRouter. When it is used, the worker waits and searches answer 429.

## Website

`web/` is Next.js and Material UI. It passes a search to the API, so no CORS is needed. Its types are generated from
`web/openapi.json`, which a backend test keeps equal to the API: a change that breaks the website fails its build. The user's location never leaves the
browser: distances are computed there. So do excluded foods and the list of last searches, in `localStorage`. The API
saves every search too, without who made it: see Statistics.
