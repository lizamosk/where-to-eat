import { beforeEach, expect, test, vi } from "vitest";
import { loadCities } from "./api";
import { countryName, findCity, isAvailable, VALENCIA } from "./cities";
import {
  type Answer,
  boldWords,
  type Dish,
  discover,
  metersBetween,
  originalName,
  type Place,
  withDistances,
} from "./discover";
import { findPlaces, NO_FILTERS, parseExcluded, priceSteps, relaxFilters, uncheckedCount } from "./filters";
import { formatDistance, formatPrice, formatPriceRange, joinWords } from "./format";
import { readStored, saveSearch, updateSearch } from "./storage";
import text, { fill, plural } from "./text";

const dish = (name: string, match: Dish["match"], more: Partial<Dish> = {}): Dish => ({
  name,
  name_original: name,
  match,
  ingredients: [],
  price_cents: null,
  currency: null,
  allergens: null,
  diets: null,
  ...more,
});
const place = (name: string, dishes: Dish[], more: Partial<Place> = {}): Place => ({
  id: name,
  name,
  dishes,
  address: null,
  maps_url: "https://maps.example/",
  menu_url: "https://a.example/",
  location: { latitude: 39, longitude: 0 },
  ...more,
});
const answerOf = (...places: Place[]): Answer => ({ similar: [], maybe: [], places });
const answer = answerOf(place("Near", [dish("tart", "similar")]), place("Far", [dish("cake", "exact")]));
const titles = (places: Place[]) =>
  places.map(({ name, dishes }) => `${name}: ${dishes.map((dish) => dish.name).join(", ")}`);

let quota: number;
beforeEach(() => {
  const data = new Map<string, string>();
  quota = Infinity;
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => {
      if (value.length > quota) throw new Error("full");
      data.set(key, value);
    },
  });
});
const saved = () => JSON.parse(readStored("searches") ?? "[]").map((search: { dish: string }) => search.dish);

test("keeps the last 20 searches, each one once", () => {
  for (let n = 1; n <= 22; n++) saveSearch({ dish: `dish ${n}`, city: "Valencia" }, answer, false);
  expect(saved()).toHaveLength(20);
  expect(saved()[0]).toBe("dish 22");
  saveSearch({ dish: "Dish 10", city: "Valencia" }, answer, false);
  expect(saved().slice(0, 2)).toEqual(["Dish 10", "dish 22"]);
  expect(saved()).not.toContain("dish 10");
});

test("drops the oldest searches when the storage is full", () => {
  saveSearch({ dish: "a", city: "Rome" }, answer, false);
  quota = readStored("searches")!.length + 50;
  saveSearch({ dish: "b", city: "Rome" }, answer, false);
  expect(saved()).toEqual(["b"]);
});

test("places have the best match first, then the closest one or the API's order", () => {
  const places = [
    place("Crepes", [dish("crepe", "alternative")], { distance_m: 1 }),
    place("Odd", [dish("odd", "new" as Dish["match"])], { distance_m: 2 }),
    place("Far", [dish("cake", "exact"), dish("tart", "similar")], { distance_m: 9 }),
    place("Tarts", [dish("tart", "similar")], { distance_m: 3 }),
    place("Near", [dish("cake", "exact")], { distance_m: 5 }),
  ];
  expect(titles(findPlaces(places, NO_FILTERS))).toEqual([
    "Near: cake",
    "Far: cake, tart",
    "Tarts: tart",
    "Crepes: crepe",
    "Odd: odd",
  ]);
  expect(
    titles(
      findPlaces(
        places.map((place) => ({ ...place, distance_m: undefined })),
        NO_FILTERS,
      ),
    ),
  ).toEqual(["Far: cake, tart", "Near: cake", "Tarts: tart", "Crepes: crepe", "Odd: odd"]);
});

test("hides excluded foods, and dishes that were not checked", () => {
  const checked = (name: string, allergens: Dish["allergens"]) => dish(name, "exact", { allergens });
  const places = [place("A", [checked("cake", ["milk", "eggs"]), checked("salad", []), checked("soup", null)])];
  const names = (excluded: string[]) => titles(findPlaces(places, { ...NO_FILTERS, excluded }));
  expect(names([])).toEqual(["A: cake, salad, soup"]);
  expect(names(["milk"])).toEqual(["A: salad"]);
  expect(names(["fish"])).toEqual(["A: cake, salad"]);
  expect([uncheckedCount(places, ["fish"]), uncheckedCount(places, [])]).toEqual([1, 0]);
});

test("filters by price and match, and moves a place that lost its best match", () => {
  const places = [
    place("A", [dish("cake", "exact", { price_cents: 1650 }), dish("tart", "similar", { price_cents: 1400 })]),
    place("B", [dish("cake", "exact")]),
    place("C", [dish("cake", "exact", { price_cents: 300 })]),
  ];
  const names = (filters: object) => titles(findPlaces(places, { ...NO_FILTERS, ...filters }));
  expect(names({ maxCents: 1400 })).toEqual(["B: cake", "C: cake", "A: tart"]);
  expect(names({ maxCents: 1400, includeUnpriced: false })).toEqual(["C: cake", "A: tart"]);
  expect(names({ minCents: 1600 })).toEqual(["A: cake", "B: cake"]);
  expect(names({ minCents: 300, maxCents: 1400, includeUnpriced: false })).toEqual(["C: cake", "A: tart"]);
  expect(names({ includeUnpriced: false })).toEqual(["A: cake, tart", "C: cake"]);
  expect(names({ bestOnly: true })).toEqual(["A: cake", "B: cake", "C: cake"]);
  expect(names({ bestOnly: true, maxCents: 200, includeUnpriced: false })).toEqual([]);
});

test("excluded foods stay if the other filters hide everything", () => {
  const places = [place("A", [dish("cake", "exact", { price_cents: 900, allergens: ["milk"] })])];
  const filters = { ...NO_FILTERS, maxCents: 100, bestOnly: true };
  expect(relaxFilters(places, { ...filters, excluded: ["fish"] })).toEqual({ ...NO_FILTERS, excluded: ["fish"] });
  expect(relaxFilters(places, { ...filters, excluded: ["milk"] })).toEqual(NO_FILTERS);
});

test("the price filter has only limits that change something", () => {
  const prices = [9300, 280, 300, 1650, null, 1601].map((price_cents) => dish("cake", "exact", { price_cents }));
  expect(priceSteps([place("A", prices)])).toEqual([
    { minCents: 280, maxCents: 300 },
    { minCents: 1601, maxCents: 1700 },
    { minCents: 9300, maxCents: 9300 },
  ]);
  expect(priceSteps([place("A", [dish("cake", "exact")])])).toEqual([]);
});

test("the words of the search are bold in the ingredients", () => {
  const bold = (text: string, search: string) =>
    boldWords(text, search)
      .filter((part) => part.bold)
      .map((part) => part.text);
  expect(bold("Shredded beef, rice, jalapeño", "Beef with rice")).toEqual(["beef", "rice"]);
  expect(bold("Egg, crème, hamburger", "eggs creme ham")).toEqual(["Egg", "crème"]);
  expect(
    boldWords("Rice, beans", "rice")
      .map((part) => part.text)
      .join(""),
  ).toBe("Rice, beans");
});

test("the stored choice can be broken", () => {
  for (const raw of [undefined, null, "", "{", "null", "5", '"milk"', '{"milk":1}'])
    expect(parseExcluded(raw)).toEqual([]);
  expect(parseExcluded('["nuts","unicorn",7,"milk","nuts"]')).toEqual(["milk", "nuts"]);
});

test("puts values into a text, for one or for many", () => {
  expect(fill("{dish} in {city}, {dish}", { dish: "$& cake", city: "Rome" })).toBe("$& cake in Rome, $& cake");
  expect([0, 1, 2].map((count) => plural(text.units.dishes, count))).toEqual(["0 dishes", "1 dish", "2 dishes"]);
});

test("joins words", () => {
  expect([["milk"], ["milk", "nuts"], ["gluten", "milk", "nuts"]].map(joinWords)).toEqual([
    "milk",
    "milk and nuts",
    "gluten, milk and nuts",
  ]);
});

test("prices and distances", () => {
  expect(formatPrice(550, "EUR")).toBe("€5.50");
  expect(formatPrice(1200, "EUR")).toBe("€12");
  expect(formatPrice(550, null)).toBe("5.5");
  expect(formatPrice(550, "euro")).toBe("5.5");
  expect([3, 347, 999, 1240, 152_300].map(formatDistance)).toEqual(["10 m", "350 m", "1.0 km", "1.2 km", "152 km"]);
});

test("cities come from the API, and the page opens without it", async () => {
  const cities = [{ name: "Rome", country: "IT" }];
  vi.stubGlobal("fetch", async () => Response.json(cities));
  expect(await loadCities()).toEqual(cities);
  expect(findCity(cities, "Rome")).toBe(cities[0]);
  expect(findCity(cities, "Atlantis") ?? findCity(cities, null)).toBeUndefined();
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.stubGlobal("fetch", async () => Response.json({ error: "x" }, { status: 500 }));
  expect(await loadCities()).toEqual([VALENCIA]);
  vi.stubGlobal("fetch", async () => Promise.reject(new Error("off")));
  expect(await loadCities()).toEqual([VALENCIA]);
  expect([VALENCIA, ...cities].map(isAvailable)).toEqual([true, false]);
  expect([countryName("ES"), countryName("GB")]).toEqual(["Spain", "United Kingdom"]);
});

test("the original name is shown only when it says something new", () => {
  const named = (name: string, name_original: string) => originalName(dish(name, "exact", { name_original }));
  expect(named("Basque cheesecake", "Tarta de queso vasca")).toBe("Tarta de queso vasca");
  expect(named("Miso ramen", "MISO RAMEN")).toBeNull();
  expect(named("Creme brulee", "Crème brûlée")).toBeNull();
  expect(named("Ramen", "ラーメン")).toBe("ラーメン");
});

test("a price range names only the limits it has", () => {
  const range = (minCents: number | null, maxCents: number | null) => formatPriceRange({ minCents, maxCents }, "EUR");
  expect(range(null, null)).toBe("Any price");
  expect(range(null, 1700)).toBe("Up to €17");
  expect(range(1250, null)).toBe("From €12.50");
  expect(range(1250, 1700)).toBe("€12.50–€17");
});

test("distances are counted in the browser", () => {
  const here = { latitude: 39.4699, longitude: -0.3763 };
  expect(metersBetween(here, { latitude: 39.4699, longitude: -0.3763 })).toBe(0);
  expect(metersBetween({ latitude: 0, longitude: 0 }, { latitude: 0, longitude: 1 })).toBe(111_195);
  const near = withDistances(
    {
      ...answerOf(place("A", [], { location: { latitude: 39.48, longitude: -0.3763 } })),
      maybe: [place("B", [], { location: { latitude: 39.4699, longitude: -0.3763 } })],
    },
    here,
  );
  expect([near.places[0].distance_m, near.maybe[0].distance_m]).toEqual([1123, 0]);
  expect(withDistances(near, null).places[0].distance_m).toBeUndefined();
  expect(JSON.stringify({ ...near, maybe: [] })).not.toContain("39.4699");
});

test("an update keeps the search in its place", () => {
  const first = saveSearch({ dish: "a", city: "Rome" }, answer, false);
  vi.setSystemTime(Date.now() + 1000);
  saveSearch({ dish: "b", city: "Rome" }, answer, false);
  updateSearch(first.id, { ...answer, similar: ["pie"] }, true);
  updateSearch("unknown", answer, true);
  const list = JSON.parse(readStored("searches")!);
  expect(list.map((search: { dish: string }) => search.dish)).toEqual(["b", "a"]);
  expect(list[1]).toMatchObject({ located: true, answer: { similar: ["pie"] } });
  vi.useRealTimers();
});

test("the answer of the API, or why there is none", async () => {
  const reply = (status: number, body: unknown) =>
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json(body, { status })),
    );
  const search = () => discover({ dish: "cake", city: "Rome" });
  reply(200, answer);
  expect(await search()).toEqual(answer);
  expect(fetch).toHaveBeenCalledExactlyOnceWith(
    "/api/discover",
    expect.objectContaining({ body: '{"dish":"cake","city":"Rome"}' }),
  );
  reply(400, { error: "This is not a dish" });
  await expect(search()).rejects.toThrow("This is not a dish");
  reply(429, { error: "limit" });
  await expect(search()).rejects.toThrow("The search limit is used up");
  reply(502, { error: "the AI did not answer" });
  await expect(search()).rejects.toThrow(text.errors.service);
  vi.stubGlobal("fetch", async () => Promise.reject(new Error("offline")));
  await expect(search()).rejects.toThrow(text.errors.service);
});
