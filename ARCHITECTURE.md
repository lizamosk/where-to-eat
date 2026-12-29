# Architecture (MVP)

Flask API, Postgres 18, Google Maps and Mistral 5 Flash on OpenRouter. Runs locally and in the cloud, without login.

| File | What is inside |
|---|---|
| `server/app.py` | The endpoints, background search, and the `flask` commands |
| `server/maps.py` | Google requests |
| `server/restaurants.py` | Cities, restaurants, their Google and Overture IDs, the import |
| `server/states.py` | The states: what may follow what, late calls, stuck checks |
| `server/overture_places.py` | Downloads the Overture file. Run it by hand |
| `server/overture.py` | Reads the Overture file |
| `server/menus.py` | AI, menu download, dish search |
| `web/app/` | Pages, and `/api/discover`, which passes the search to Flask, so no CORS is needed |
| `web/components/`, `web/lib/` | Search form, results, recent searches |
| `server/db.py`, `server/schema.sql` | Postgres tables: see "Tables" |

## API

A new search takes long, so it runs in the background and the caller asks again.

| Request | Answer |
|---|---|
| `POST /discover` `{city, dish, min_rating?, more?}` | 200: a finished answer. 202: the search runs. 400: not a dish, or a city we don't have |
| `GET /cities` | `[{name, country}]`. `country` is the ISO code. `city` can be "Malaga" or "Málaga, ES" |
| `GET /discover/<id>` | 200 with the same format, 404 if unknown. Ask until `state` is not `searching` |

```
{"id", "state", "checked", "total", "places", "similar", "google", "maybe", "error"}
```

- `state`: `searching`, `done` or `failed`.
- `checked` of `total`: Google's places. `total` is `null` until Google answered, and stays `null` if we did
  not ask it (`done`). `more: true` asks it then.
- `places`: best match first. A place that is still checked is only counted. `places[].location` is for the caller to
  show the distance: the user's location never comes to the server.
- `maybe`: up to 30 of our restaurants with the food in their name, whose menu we don't have. Empty with `min_rating`.

## Discover: city + dish

A search is shared by all users. The same city, dish and `min_rating` again (letter case and extra spaces don't
matter) gets the saved answer for 7 days, or joins the search that runs now, without Google and AI. For new words,
step 1 also gives a standard name: "salad with chicken" → "chicken salad". If that name is known, we stop there, and
remember the words. "Vegan burger" and "burger" stay different. A unique key in `searches` lets only one of two
parallel requests start a search.
A new search does this:

1. **AI** turns the dish into words: "healthy chicken salad" → `chicken` + (`salad`, `bowl`, `poke`), and similar
   dishes. Food the user does not want is ignored: "without cheese" searches as if it was not written.
2. **Postgres** looks for these words in all saved menus of the city, and in the names of restaurants without a menu, for `maybe`. This is the first
   answer (202). With 5 or more places (`ENOUGH_PLACES`) that have an `exact` or `similar` dish, it is also the last one
   (200): Google is not free. The website then shows "Search for more places", which sends `more: true`.
3. In a background thread, **Google** `search_places` returns a summary and up to 10 places with coordinates. It is
   asked for fewer than 5 places, or with `more`.
4. For each place, all at the same time:
   - checked in the last 90 days → use it;
   - if not → **our code** opens the website and downloads its menus (up to 4: food, lunch, desserts...), **AI** reads the
     dishes, without drinks. Wine and drinks lists are not opened. A PDF that is on several pages is read once. The same menu in another language is not read (`/es/carta`, `/en/menu`) or not saved (the same prices).
     A menu with 80% of its dish names in a bigger one (not fewer dishes or prices) is not saved either, if none of its
     other dishes has a price: the bigger one stays.
     Links to delivery services (Glovo, Uber Eats...) and links with `catering` in the path are never read.
     An unchanged menu costs no AI: we compare a hash of its files and of the text from the first dish to the last price,
     so another date or cookie text on the page does not matter. A page without dishes is also paid only once. A menu that does not open now keeps its dishes.
     A menu too long for one AI answer is read in halves, at most 4 parts.
   - Fewer than 5 dishes can be only a teaser: we also read the menu links on those pages (never the links of links,
     never menus for groups), then what else the website has. A tiny menu that is all there is stays, without asking Google or the
     paid web search.
   - A chain's site links the menus of all branches. We skip links that name another city of our country (from `cities`), or another place
     (a word from the streets of our city) where ours has our name, street or city. Links with our city come first.
   - We follow each site's `robots.txt` (asked once a day). If it does not allow us, the restaurant is `blocked` for 90 days.
     The website comes from our `restaurants` (from Overture, free). If it is missing, dead or has no menu, **Google** gives it, with the rating,
     while free lookups remain. If the website's page is gone (404, 410), we try the folders above it that have the
     restaurant's name.
   - The website is shared by several restaurants and has no menu link → we follow the link with this restaurant's name.
   - Several branches of a chain with the same menu → **AI** reads it once, the others copy the saved dishes. The same
     menu is the same hash, or the same address read by another restaurant in the last day: some pages change their
     text on every load. "Not a menu" is shared too, but only inside one city.
5. No menu on the website → **AI** searches the web, for 2 places per search, first come first served. It prefers the
   restaurant's own website. Next time we try the restaurant's website again before the link that AI found.
6. After each place, **Postgres** searches the menus again and the row in `searches` gets the new answer. No AI here,
   so it is free.
   - Every group needs one word, in the name, the name on the menu or the ingredients. The main food ("pancake") must
     be in the dish name. `exact`: your words are in the name.
   - `alternative`: a similar dish ("salmon crepe"): all its words anywhere, its kind of dish in the name.
   - A diet ("vegan", "gluten free") must be in the dish name, or marked on the menu (`diets`). An ingredient is not
     enough. If AI misses a diet that you typed, our code adds it. Diet searches don't show Google's summary.
   - No `exact` or `similar` in any place → also dishes with only the main food. For "berry tiramisu", tiramisu with
     other fruit is `near` (AI gives these wider words in step 1), any other tiramisu is `partial`.
   - Order everywhere: `exact`, `similar`, `alternative`, `near`, `partial`.

How a search ends:

- `done`, saved for 7 days.
- An error in a place, or 5 minutes are not enough: `done`, but the next request searches again. Slow menus are still
  read and saved, the finished answer stays.
- Google or a limit fails: `done` with our saved places, and the next request searches again. `failed` if we have none.
- Anything unexpected: `failed`. A search older than 6 minutes (the server was stopped) becomes `failed`.

The background thread lives in the Flask process: hosting must keep it running (and give it CPU) after the response
is sent. A stopped process loses its running searches. Several processes are fine: they share the rows.

Words are compared without accents and endings (`server/schema.sql`): "jamon" finds "jamón", "anchovy" finds
"anchovies", "ham" does not find "hamburger".

Menus can be text, PDF or pictures, also when the PDF or picture is inside a page.
PDF pages become pictures on our side, the same way as menu pictures, so every file is read as images.
We send up to 8 files and 20 pictures per menu.

Dishes and prices that are not in the page text are removed. PDFs and pictures can't be checked this way.
Syrups, sauces, dressings, toppings and extras are not dishes.

Addresses come from Google with the website, or from a cheaper request when we already have the menu.

## Tables

`server/schema.sql` has them with all rules. Data that is not a key fact or on the website is in `attributes` (jsonb).

| Table | One row is |
|---|---|
| `cities` | A city: ISO country, English name, GeoNames ID. From `server/cities.csv`: 114 big or popular cities in Europe, without Russia, Belarus and Ukraine |
| `restaurants` | A restaurant: name, address, coordinates, website, `state`, `checked_at` |
| `restaurant_sources` | Its ID at Google or Overture. One restaurant can have several |
| `menus` | A menu of a restaurant: address, hash of the text |
| `dishes` | A dish of a menu: English and original name, ingredients, allergens, diets, price |
| `searches` | A search: city, standard dish name, `min_rating`, typed `words`, `state`, the growing `answer`, `error`, `expires_at` |
| `usage` | What we used this month: AI money, Google requests |

The table refuses the same restaurant twice: the same name (letters only, no accents) within about 100 meters.

**Google Maps links** need no request to Google: with a Google ID the link opens that place, without one it searches
for our name and address.

Expired `searches` are deleted after 7 more days. Errors of Google and crashes are in the server's log.

## States

Every change goes through `states.move()`. A change that is not here is an error, and does nothing.

| Column | Changes |
|---|---|
| `restaurants.state` | `new`, `no_website`, or any result → `checking` → a result: `ready`, `no_menu`, `blocked`, `unreachable`, `website_gone` or `failed` |
| | `new`, `no_website` or a result → `new` or `no_website`, when `flask import-overture` adds, changes or removes the website. `ready` only if the website is our correction |
| `searches.state` | `searching` → `done` or `failed` |

- `move()` also compares `updated_at` with what the caller read. Of two callers only one gets the restaurant, and one
  that comes back late can't replace newer data.
- `restaurants.state` is where the restaurant is in our system. `new`: never checked, has a website. `no_website`:
  never checked, we know no website; a search still checks it, because Google may know one. `ready`: it has a menu.
  `unreachable`: no answer, no such address, or a server error. `failed`: our check did not end, for example the AI
  limit was used. `no_menu`: the website works but has no menu, or the page is gone (404). `blocked`: `robots.txt`
  does not allow us. `flask read-menus` always tries `unreachable` and `failed` again, and `no_menu`, `blocked` and
  `website_gone` after 90 days or with a higher `CHECK_VERSION`, and with a higher `CHECK_VERSION` also `ready` ones
  with fewer than 5 dishes. A search tries `failed` again at once, `unreachable` and `website_gone` after a day,
  because Google can know another website, and the others after 90 days.
- `website_gone`: the domain does not exist any more, the restaurant can still be open. Only after two checks in a row
  that are at least a day apart, because without internet every domain looks like this. The first one is in
  `attributes.no_domain_since`.
- A menu check that takes more than 10 minutes is stuck (the server was stopped): the next search makes it `failed`, and
  it can be checked again. For a search it is 6 minutes.

## Allergens and diets

The same AI call that reads a menu gives each dish its `allergens` (the 14 of the EU) and `diets`. Allergens are what
the menu marks plus what the dish normally contains, so they are a guess: when it is likely, it is listed. Diets are
only what the menu itself says. Both are `null` for dishes read before this.
A diet that the allergens of the same dish rule out is not saved (`without_conflicts()`): "vegan" with milk, "gluten
free" with gluten. "Lactose free" with milk stays: there is lactose-free milk.

`flask refresh` reads old menus again (checked over 90 days ago, or an earlier `MENU_VERSION`). An unchanged menu of the
current version costs no AI. A failed reading keeps the old dishes and version.

## Website

- `/` is rendered on the server for every visit. After that everything runs in the browser, without page loads.
- One row is one dish. From 11 rows only the visible ones are on the page (TanStack Virtual).
- The last 20 searches with their results are in the browser's `localStorage`. `/?s=id` opens one without a request.
- The app asks about the location before the first search and remembers the answer.
- "Exclude foods" hides dishes by their `allergens`, in the browser and without a new search. Dishes that were not
  checked are hidden too, and so is Google's summary. The choice stays in `localStorage`.
- The list of cities comes from `GET /cities` when the page is rendered. Without the API it has only Valencia.
- A dish shows its name on the menu under the English one, if they are different.

## Rating

The website does not ask for a rating. The API still accepts `min_rating` (0 if you don't send it) and removes lower
rated places, but only when Google was asked for the website. Saved menus and `maybe` are skipped then. To do: get ratings for saved
menus too, then add a rating control.

## Where restaurants come from

- **Overture**: `server/overture_places.py` saves Valencia's restaurants, cafes, bars and catering to
  `server/overture.db`, only with confidence above 0.95. `flask import-overture` copies them to `restaurants`. Websites
  in `server/websites.csv` are our corrections and win. The same place again becomes one more row in
  `restaurant_sources`. Not copied: bars and pubs without their own website (tapas bars are), betting shops, and
  addresses in another town (`is_wanted()` in `server/overture.py`). A place that is not in the file any more, or not
  wanted, is removed, unless Google knows it too or we have checked its menu. `flask read-menus` reads their menus,
  except for bars, delivery and catering (`is_worth_reading()`): these wait until a search needs them. A name that only
  says the kind of place ("Restaurant", "La Pizza") is replaced by the name on the menu, if it has one.
- **Google**: for a place it returns, we look for our restaurant by its Google ID, then by name and coordinates, and keep
  the ID. If we don't have it, we save it under the name that AI reads on its menu (never Google's). Without a
  name there we show the menu link and save nothing.

A restaurant that only Google knew has no coordinates, so the table can't see that Overture has it too. When Google returns
it again, we look for a restaurant with a similar name within 200 meters of Google's location, and merge the two: the menu
of one, the coordinates, address and website of the other. `flask merge` does it by hand, for different names.

The website's footer and `README.md` name the sources: GeoNames (CC BY 4.0) and Overture Maps.

## Limits

| Limit | Value | Where |
|---|---|---|
| Website lookups | 1,000 per month | `MONTHLY_LOOKUPS` in `server/maps.py` |
| Address lookups | 10,000 per month | `MONTHLY_ADDRESSES` in `server/maps.py` |
| Web searches | 2 per search | `WEB_SEARCHES` in `server/app.py` |
| One search | 5 minutes | `SEARCH_SECONDS` in `server/states.py` |

Menus, pictures and PDF pages are read as images locally. Measured in December 2026: about 0.4 cents for a picture or PDF menu. Mistral has a 50% discount now, so later it can be double. The app counts the real cost that OpenRouter reports. The AI spending limit is only at OpenRouter: the limit of the key. When it is used, new searches and `flask read-menus` stop with a clear message.

## Google rules

- Show `google.summary` together with `google.sources`. Don't mix it with our menu data.
- `restaurant_sources` keeps Google's place ID. We never save Google's names, addresses, ratings or coordinates in our restaurants.
- `searches` keeps whole answers for 7 days (deleted 7 days later), with Google's summary, names, addresses, ratings and coordinates.
  The browser keeps the last 20 answers too, without a time limit.
  Google's terms restrict saving this content: check them before the app is public.
- The demo key is only for testing: 100 requests per day for each API.

## Later, when needed

| When | Add |
|---|---|
| Friends join | Login, hosting |
| Many places without a menu | Menu photo upload |
| Menus that need JavaScript | Headless browser |
