import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { loadCities } from "./api";
import { countryName, findCity, VALENCIA } from "./cities";
import { addNew, type Answer, type Dish, excludeRows, formatDistance, formatPrice, isReal, joinWords, metres, newRows, originalName, parseExcluded, toRows, withAddresses, withDistances, withoutDistances } from "./discover";
import { EVERY, poll } from "./poll";
import { readStored, remember, update } from "./storage";

const dish = (name: string, match: Dish["match"]): Dish => ({ name, match, ingredients: [], price: null, currency: null });
const place = (name: string, dishes: Dish[]) => ({ name, dishes, address: null, maps_url: null, menu: null, error: null });
const answer: Answer = {
  google: { summary: null, sources: [] },
  similar: [],
  places: [place("Near", [dish("tart", "similar")]), place("Far", [dish("cake", "exact")])],
};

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
const saved = () => JSON.parse(readStored("recent") ?? "[]").map((search: { dish: string }) => search.dish);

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
  quota = readStored("recent")!.length + 50;
  remember({ dish: "b", city: "Rome" }, answer, false);
  expect(saved()).toEqual(["b"]);
});

test("rows are by distance with a location, in the API's order without it", () => {
  const places = [place("Far", [dish("tart", "similar")]), { ...place("Near", [dish("cake", "exact")]), distance_m: 5 }];
  expect(toRows({ ...answer, places }, true).map((row) => row.dish.name)).toEqual(["cake", "tart"]);
  expect(toRows({ ...answer, places }, false).map((row) => row.dish.name)).toEqual(["tart", "cake"]);
});

test("hides excluded foods, and dishes that were not checked", () => {
  const checked = (name: string, allergens?: string[] | null) => ({ ...dish(name, "exact"), allergens });
  const places = [place("A", [checked("cake", ["milk", "eggs"]), checked("salad", []), checked("soup", null), checked("old")])];
  const rows = toRows({ ...answer, places }, true);
  const names = (excluded: string[]) => excludeRows(rows, excluded).shown.map((row) => row.dish.name);
  expect(names([])).toEqual(["cake", "salad", "soup", "old"]);
  expect(names(["milk"])).toEqual(["salad"]);
  expect(names(["fish"])).toEqual(["cake", "salad"]);
  expect(excludeRows(rows, ["fish"]).unchecked).toBe(2);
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
  expect(formatPrice(5.5, "EUR")).toBe("€5.50");
  expect(formatPrice(12, "EUR")).toBe("€12");
  expect(formatPrice(5.5, null)).toBe("5.5");
  expect(formatPrice(5.5, "euro")).toBe("5.5");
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
  const named = (name: string, name_original?: string) => originalName({ ...dish(name, "exact"), name_original });
  expect(named("Basque cheesecake", "Tarta de queso vasca")).toBe("Tarta de queso vasca");
  expect(named("Miso ramen", "MISO RAMEN")).toBeNull();
  expect(named("Creme brulee", "Crème brûlée")).toBeNull();
  expect(named("Ramen", "ラーメン")).toBe("ラーメン");
  expect(named("Soup")).toBeNull();
});

const found = (name: string, dishes: Dish[], more: object = {}) => ({ ...place(name, dishes), ...more });
const answerOf = (...places: ReturnType<typeof found>[]): Answer => ({ ...answer, places });
const titles = (rows: { dish: Dish }[]) => rows.map((row) => row.dish.name);

test("real matches come first, an unknown match is not real", () => {
  const rows = toRows(
    answerOf(
      found("A", [dish("crepe", "alternative"), dish("odd", "new" as Dish["match"])], { distance_m: 1 }),
      found("B", [dish("cake", "exact")]),
      found("C", [dish("tart", "similar")], { distance_m: 5 }),
    ),
    true,
  );
  expect(titles(rows)).toEqual(["tart", "cake", "crepe", "odd"]);
  expect(titles(rows.filter(isReal))).toEqual(["tart", "cake"]);
});

test("distances are counted in the browser", () => {
  const here = { lat: 39.4699, lng: -0.3763 };
  expect(metres(here, { latitude: 39.4699, longitude: -0.3763 })).toBe(0);
  expect(metres({ lat: 0, lng: 0 }, { latitude: 0, longitude: 1 })).toBe(111_195);
  const far = { ...answerOf(found("A", [], { location: { latitude: 39.48, longitude: -0.3763 } }), found("B", [], { location: null })), maybe: [] };
  const near = withDistances(far, here);
  expect(near.places.map((p) => p.distance_m)).toEqual([1123, undefined]);
  expect(withDistances(near, null)).toBe(near);
  expect(withoutDistances(near).places[0].distance_m).toBeUndefined();
  expect(JSON.stringify(near)).not.toContain("39.4699");
});

test("new dishes are counted and added, nothing vanishes", () => {
  const shown = answerOf(found("A", [dish("cake", "exact"), dish("plain", "partial")]), found("Gone", [dish("tart", "near")]));
  const latest = answerOf(
    found("A", [dish("cake", "exact"), { ...dish("pie", "exact"), allergens: ["milk"] }]),
    found("B", [{ ...dish("cake", "similar"), allergens: [] }]),
  );
  expect(titles(newRows(shown, latest))).toEqual(["pie", "cake"]);
  expect(excludeRows(newRows(shown, latest), ["milk"]).shown).toHaveLength(1);
  const both = addNew(shown, latest);
  expect(titles(toRows(both, false))).toEqual(["cake", "pie", "cake", "plain", "tart"]);
  expect(newRows(both, latest)).toEqual([]);
});

test("a late address is filled in, nothing else changes", () => {
  const cafe = { ...place("Cafe", [dish("cake", "exact")]), maps_url: "https://maps/1" };
  const shown = { ...answer, places: [cafe, place("Far", [])] };
  const latest = { ...answer, places: [place("New", [dish("pie", "exact")]), { ...cafe, address: "Street 1" }] };
  expect(withAddresses(shown, latest).places).toEqual([{ ...cafe, address: "Street 1" }, place("Far", [])]);
});

test("an older saved search is finished and has no new fields", () => {
  const old = JSON.parse('{"google":{"summary":null,"sources":[]},"similar":[],"places":[{"name":"A","address":null,"maps_url":null,"menu":null,"error":null,"distance_m":12,"dishes":[{"name":"cake","match":"similar","ingredients":[],"price":null,"currency":null}]}]}') as Answer;
  expect(old.state).toBeUndefined();
  expect(toRows(withDistances(old, { lat: 1, lng: 1 }), true)[0].place.distance_m).toBe(12);
  expect(withoutDistances(old).maybe).toBeUndefined();
});

test("an update keeps the search in its place", () => {
  const first = remember({ dish: "a", city: "Rome" }, answer, false);
  vi.setSystemTime(Date.now() + 1000);
  remember({ dish: "b", city: "Rome" }, answer, false);
  update(first.id, { ...answer, state: "done" }, true);
  update("unknown", answer, true);
  const list = JSON.parse(readStored("recent")!);
  expect(list.map((search: { dish: string }) => search.dish)).toEqual(["b", "a"]);
  expect(list[1]).toMatchObject({ located: true, answer: { state: "done" } });
  vi.useRealTimers();
});

describe("polling", () => {
  let page: EventTarget & { hidden: boolean };
  let replies: (() => Promise<Response>)[];
  const running = async () => Response.json({ ...answer, state: "searching" });
  const finished = (state: string) => async () => Response.json({ ...answer, state });
  const broken = async () => new Response("bad gateway", { status: 502 });
  const offline = async (): Promise<Response> => {
    throw new Error("offline");
  };

  beforeEach(() => {
    vi.useFakeTimers();
    page = Object.assign(new EventTarget(), { hidden: false });
    vi.stubGlobal("document", page);
    replies = [];
    vi.stubGlobal("fetch", vi.fn(() => (replies.shift() ?? running)()));
  });
  afterEach(() => vi.useRealTimers());
  const start = (wait = EVERY) => {
    const onAnswer = vi.fn();
    const onGiveUp = vi.fn();
    return { onAnswer, onGiveUp, stop: poll("abc", wait, onAnswer, onGiveUp) };
  };
  const tick = (times = 1) => vi.advanceTimersByTimeAsync(EVERY * times);
  const show = (hidden: boolean) => {
    page.hidden = hidden;
    page.dispatchEvent(new Event("visibilitychange"));
  };

  test.each(["done", "failed"])("asks until %s", async (state) => {
    replies = [running, finished(state)];
    const { onAnswer, onGiveUp } = start();
    await tick(10);
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(onAnswer).toHaveBeenLastCalledWith(expect.objectContaining({ state }));
    expect(onGiveUp).not.toHaveBeenCalled();
  });

  test("retries, and gives up after 5 failures in a row", async () => {
    replies = [broken, offline, broken, broken, running, broken, offline, broken, offline, broken, running];
    const { onAnswer, onGiveUp } = start();
    await tick(20);
    expect(fetch).toHaveBeenCalledTimes(10);
    expect(onAnswer).toHaveBeenCalledTimes(1);
    expect(onGiveUp).toHaveBeenCalledExactlyOnceWith(false);
  });

  test("no news is not reported, and is not a failure", async () => {
    replies = [running, broken, offline, broken, broken, running, broken, offline, broken, broken, running, finished("done")];
    const { onAnswer, onGiveUp } = start();
    await tick(20);
    expect(fetch).toHaveBeenCalledTimes(12);
    expect(onAnswer).toHaveBeenCalledTimes(2);
    expect(onGiveUp).not.toHaveBeenCalled();
  });

  test("stops on an unknown search", async () => {
    replies = [async () => Response.json({ error: "No such search" }, { status: 404 })];
    const { onGiveUp } = start(0);
    await tick(3);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(onGiveUp).toHaveBeenCalledExactlyOnceWith(true);
  });

  test("stops when asked, also with a request on its way", async () => {
    let answerNow: (response: Response) => void = () => {};
    replies = [() => new Promise((resolve) => (answerNow = resolve))];
    const { onAnswer, stop } = start();
    await tick();
    stop();
    answerNow(Response.json({ ...answer, state: "searching" }));
    await tick(5);
    show(false);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(onAnswer).not.toHaveBeenCalled();
  });

  test("never has two requests at once", async () => {
    let answerNow: (response: Response) => void = () => {};
    replies = [() => new Promise((resolve) => (answerNow = resolve))];
    start();
    await tick(4);
    show(true);
    show(false);
    expect(fetch).toHaveBeenCalledTimes(1);
    answerNow(Response.json({ ...answer, state: "searching" }));
    await tick();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  test("waits while the tab is hidden, then asks at once", async () => {
    start();
    await tick();
    show(true);
    await tick(5);
    expect(fetch).toHaveBeenCalledTimes(1);
    show(false);
    expect(fetch).toHaveBeenCalledTimes(2);
    await tick();
    expect(fetch).toHaveBeenCalledTimes(3);
  });
});
