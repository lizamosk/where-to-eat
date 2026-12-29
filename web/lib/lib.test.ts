import { beforeEach, expect, test, vi } from "vitest";
import { loadCities } from "./api";
import { countryName, findCity, VALENCIA } from "./cities";
import { type Answer, type Dish, discover, excludeRows, formatDistance, formatPrice, isReal, joinWords, metres, originalName, parseExcluded, type Place, SERVICE_ERROR, toRows, withDistances } from "./discover";
import { readStored, remember, update } from "./storage";

const dish = (name: string, match: Dish["match"], more: Partial<Dish> = {}): Dish => ({
  ...{ name, name_original: name, match, ingredients: [], price_cents: null, currency: null, allergens: null, diets: null },
  ...more,
});
const place = (name: string, dishes: Dish[], more: Partial<Place> = {}): Place => ({
  ...{ id: name, name, dishes, address: null, maps_url: "https://maps.example/", menu_url: "https://a.example/", location: { latitude: 39, longitude: 0 } },
  ...more,
});
const answerOf = (...places: Place[]): Answer => ({ similar: [], maybe: [], places });
const answer = answerOf(place("Near", [dish("tart", "similar")]), place("Far", [dish("cake", "exact")]));
const titles = (rows: { dish: Dish }[]) => rows.map((row) => row.dish.name);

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
  for (let n = 1; n <= 22; n++) remember({ dish: `dish ${n}`, city: "Valencia" }, answer, false);
  expect(saved()).toHaveLength(20);
  expect(saved()[0]).toBe("dish 22");
  remember({ dish: "Dish 10", city: "Valencia" }, answer, false);
  expect(saved().slice(0, 2)).toEqual(["Dish 10", "dish 22"]);
  expect(saved()).not.toContain("dish 10");
});

test("drops the oldest searches when the storage is full", () => {
  remember({ dish: "a", city: "Rome" }, answer, false);
  quota = readStored("searches")!.length + 50;
  remember({ dish: "b", city: "Rome" }, answer, false);
  expect(saved()).toEqual(["b"]);
});

test("rows are by distance with a location, in the API's order without it", () => {
  const places = [place("Far", [dish("tart", "similar")], { distance_m: 9 }), place("Near", [dish("cake", "exact")], { distance_m: 5 })];
  expect(toRows({ ...answer, places }, true).map((row) => row.dish.name)).toEqual(["cake", "tart"]);
  expect(toRows({ ...answer, places }, false).map((row) => row.dish.name)).toEqual(["tart", "cake"]);
});

test("hides excluded foods, and dishes that were not checked", () => {
  const checked = (name: string, allergens: Dish["allergens"]) => dish(name, "exact", { allergens });
  const rows = toRows(answerOf(place("A", [checked("cake", ["milk", "eggs"]), checked("salad", []), checked("soup", null)])), true);
  const names = (excluded: string[]) => titles(excludeRows(rows, excluded).shown);
  expect(names([])).toEqual(["cake", "salad", "soup"]);
  expect(names(["milk"])).toEqual(["salad"]);
  expect(names(["fish"])).toEqual(["cake", "salad"]);
  expect(excludeRows(rows, ["fish"]).unchecked).toBe(1);
  expect(excludeRows(rows, []).unchecked).toBe(0);
});

test("the stored choice can be broken", () => {
  for (const raw of [undefined, null, "", "{", "null", "5", '"milk"', '{"milk":1}']) expect(parseExcluded(raw)).toEqual([]);
  expect(parseExcluded('["nuts","unicorn",7,"milk","nuts"]')).toEqual(["milk", "nuts"]);
});

test("joins words", () => {
  expect([["milk"], ["milk", "nuts"], ["gluten", "milk", "nuts"]].map(joinWords)).toEqual(["milk", "milk and nuts", "gluten, milk and nuts"]);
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
  expect([countryName("ES"), countryName("GB")]).toEqual(["Spain", "United Kingdom"]);
});

test("the original name is shown only when it says something new", () => {
  const named = (name: string, name_original: string) => originalName(dish(name, "exact", { name_original }));
  expect(named("Basque cheesecake", "Tarta de queso vasca")).toBe("Tarta de queso vasca");
  expect(named("Miso ramen", "MISO RAMEN")).toBeNull();
  expect(named("Creme brulee", "Crème brûlée")).toBeNull();
  expect(named("Ramen", "ラーメン")).toBe("ラーメン");
});

test("real matches come first, an unknown match is not real", () => {
  const rows = toRows(
    answerOf(
      place("A", [dish("crepe", "alternative"), dish("odd", "new" as Dish["match"])], { distance_m: 1 }),
      place("B", [dish("cake", "exact")], { distance_m: 9 }),
      place("C", [dish("tart", "similar")], { distance_m: 5 }),
    ),
    true,
  );
  expect(titles(rows)).toEqual(["tart", "cake", "crepe", "odd"]);
  expect(titles(rows.filter(isReal))).toEqual(["tart", "cake"]);
});

test("distances are counted in the browser", () => {
  const here = { latitude: 39.4699, longitude: -0.3763 };
  expect(metres(here, { latitude: 39.4699, longitude: -0.3763 })).toBe(0);
  expect(metres({ latitude: 0, longitude: 0 }, { latitude: 0, longitude: 1 })).toBe(111_195);
  const near = withDistances({ ...answerOf(place("A", [], { location: { latitude: 39.48, longitude: -0.3763 } })), maybe: [place("B", [], { location: { latitude: 39.4699, longitude: -0.3763 } })] }, here);
  expect([near.places[0].distance_m, near.maybe[0].distance_m]).toEqual([1123, 0]);
  expect(withDistances(near, null).places[0].distance_m).toBeUndefined();
  expect(JSON.stringify({ ...near, maybe: [] })).not.toContain("39.4699");
});

test("an update keeps the search in its place", () => {
  const first = remember({ dish: "a", city: "Rome" }, answer, false);
  vi.setSystemTime(Date.now() + 1000);
  remember({ dish: "b", city: "Rome" }, answer, false);
  update(first.id, { ...answer, similar: ["pie"] }, true);
  update("unknown", answer, true);
  const list = JSON.parse(readStored("searches")!);
  expect(list.map((search: { dish: string }) => search.dish)).toEqual(["b", "a"]);
  expect(list[1]).toMatchObject({ located: true, answer: { similar: ["pie"] } });
  vi.useRealTimers();
});

test("the answer of the API, or why there is none", async () => {
  const reply = (status: number, body: unknown) => vi.stubGlobal("fetch", vi.fn(async () => Response.json(body, { status })));
  const search = () => discover({ dish: "cake", city: "Rome" });
  reply(200, answer);
  expect(await search()).toEqual(answer);
  expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/discover", expect.objectContaining({ body: '{"dish":"cake","city":"Rome"}' }));
  reply(400, { error: "This is not a dish" });
  await expect(search()).rejects.toThrow("This is not a dish");
  reply(429, { error: "limit" });
  await expect(search()).rejects.toThrow("The search limit is used up");
  reply(502, { error: "the AI did not answer" });
  await expect(search()).rejects.toThrow(SERVICE_ERROR);
  vi.stubGlobal("fetch", async () => Promise.reject(new Error("offline")));
  await expect(search()).rejects.toThrow(SERVICE_ERROR);
});
