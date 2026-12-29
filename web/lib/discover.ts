export type Dish = {
  name: string;
  name_original?: string; // as on the menu. Missing in older saved searches
  ingredients: string[];
  price: number | null;
  currency: string | null;
  match: "exact" | "similar" | "alternative" | "near" | "partial";
  allergens?: string[] | null; // null or missing: not checked, as in older saved searches
  diets?: string[] | null;
};
type Location = { latitude: number; longitude: number };
type Located = { location?: Location | null; distance_m?: number | null }; // the distance is counted here, not by the API
export type Place = Located & {
  id?: string; // missing in older saved searches
  name: string;
  address: string | null;
  maps_url: string | null;
  menu: object | null;
  error: string | null;
  dishes: Dish[];
};
/** Found by name, its menu was not read. */
export type Maybe = Located & { name: string; address: string | null; maps_url: string | null };
export type Answer = {
  // Missing in older saved searches, which are finished
  id?: string;
  state?: "searching" | "done" | "failed";
  checked?: number;
  total?: number | null; // null: Google was not asked, or has not answered yet
  maybe?: Maybe[];
  error?: string | null;
  google: { summary: string | null; sources: { name: string; maps_url: string | null }[] };
  similar: string[];
  places: Place[];
};
export type Query = { dish: string; city: string; more?: boolean }; // more: also ask Google when we have enough places
export type Position = { lat: number; lng: number };

export const SERVICE_ERROR = "The search service did not answer. Check your connection and try again.";

/** The first answer. The search can still be running: see poll.ts. */
export async function discover({ dish, city, more }: Query): Promise<Answer> {
  const response = await fetch("/api/discover", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dish, city, more }),
  }).catch(() => null);
  const answer = await response?.json().catch(() => null);
  if (response?.ok && answer) {
    // With nothing to show, an earlier saved answer is better than this one
    if (answer.state === "failed" && !answer.places.some((place: Place) => place.dishes.length) && !answer.maybe?.length)
      throw new Error(answer.error ?? SERVICE_ERROR);
    return answer;
  }
  if (response?.status === 429) throw new Error("The search limit is used up. Your recent searches still open.");
  if (response?.status === 400 && answer?.error) throw new Error(answer.error);
  throw new Error(SERVICE_ERROR);
}

/** Whole metres between two points on the globe (haversine). */
export function metres(from: Position, to: Location) {
  const rad = Math.PI / 180;
  const a =
    Math.sin(((to.latitude - from.lat) * rad) / 2) ** 2 +
    Math.cos(from.lat * rad) * Math.cos(to.latitude * rad) * Math.sin(((to.longitude - from.lng) * rad) / 2) ** 2;
  return Math.round(2 * 6_371_000 * Math.asin(Math.sqrt(a)));
}

export function withDistances(answer: Answer, here: Position | null): Answer {
  if (!here) return answer; // keep the distances of a saved search
  const near = <T extends Located>(place: T) => (place.location ? { ...place, distance_m: metres(here, place.location) } : place);
  return { ...answer, places: answer.places.map(near), maybe: answer.maybe?.map(near) };
}

export function withoutDistances(answer: Answer): Answer {
  const far = <T extends Located>(place: T) => ({ ...place, distance_m: undefined });
  return { ...answer, places: answer.places.map(far), maybe: answer.maybe?.map(far) };
}

export function byDistance<T extends Located>(places: T[]) {
  return [...places].sort((a, b) => (a.distance_m ?? Number.MAX_VALUE) - (b.distance_m ?? Number.MAX_VALUE));
}

/** A match we don't know is not a real one. */
export const isReal = ({ dish }: { dish: Dish }) => dish.match === "exact" || dish.match === "similar";

/** One row per dish: real matches first, then similar dishes. Inside each, closest first or the API's order. */
export function toRows({ places }: Answer, located: boolean) {
  const rows = (located ? byDistance(places) : places).flatMap((place) => place.dishes.map((dish) => ({ dish, place })));
  return [...rows.filter(isReal), ...rows.filter((row) => !isReal(row))];
}
export type Row = ReturnType<typeof toRows>[number];

const placeKey = (place: Place) => place.id ?? place.maps_url ?? place.name;
const rowKey = ({ place, dish }: Row) => `${placeKey(place)}|${dish.name}|${dish.price}`;

/** Dishes of the latest answer that the page does not have. */
export function newRows(shown: Answer, latest: Answer) {
  const have = new Set(toRows(shown, false).map(rowKey));
  return toRows(latest, false).filter((row) => !have.has(rowKey(row)));
}

/** An address that arrived later. It does not change the order, so it needs no tap. */
export function withAddresses(shown: Answer, latest: Answer): Answer {
  const found = new Map(latest.places.map((place) => [placeKey(place), place.address]));
  return { ...shown, places: shown.places.map((place) => ({ ...place, address: place.address ?? found.get(placeKey(place)) ?? null })) };
}

/** The latest answer, plus what is on the page and no longer in it: nothing vanishes by itself. */
export function addNew(shown: Answer, latest: Answer): Answer {
  const gone = newRows(latest, shown);
  const have = new Set(latest.places.map(placeKey));
  const places = latest.places.map((place) => {
    const more = gone.filter((row) => placeKey(row.place) === placeKey(place)).map((row) => row.dish);
    return more.length ? { ...place, dishes: [...place.dishes, ...more] } : place;
  });
  return { ...latest, places: [...places, ...shown.places.filter((place) => !have.has(placeKey(place)))] };
}

/** The 14 allergens of the EU, as the API sends them. */
export const ALLERGENS = ["gluten", "milk", "eggs", "nuts", "peanuts", "fish", "crustaceans", "molluscs", "soy", "sesame", "mustard", "celery", "lupin", "sulphites"];

/** The stored choice. Anything unknown or broken is ignored. */
export function parseExcluded(raw: string | null | undefined) {
  try {
    const stored: unknown = JSON.parse(raw ?? "[]");
    return Array.isArray(stored) ? ALLERGENS.filter((food) => stored.includes(food)) : [];
  } catch {
    return [];
  }
}

/** A dish that was not checked is hidden too: we can't say it is safe. */
export function excludeRows(rows: Row[], excluded: string[]) {
  if (!excluded.length) return { shown: rows, unchecked: 0 };
  const shown = rows.filter(({ dish }) => dish.allergens && !dish.allergens.some((food) => excluded.includes(food)));
  return { shown, unchecked: rows.filter(({ dish }) => !dish.allergens).length };
}

const plain = (text: string) => text.normalize("NFKD").replace(/[^\p{L}\p{N}]/gu, "").toLowerCase();

/** What to say to the waiter. Null if it is the same as the English name. */
export const originalName = ({ name, name_original }: Dish) => (name_original && plain(name_original) !== plain(name) ? name_original : null);

export const dishCount = (count: number, kind = "") => `${count} ${kind}${count === 1 ? "dish" : "dishes"}`;

/** "gluten, milk and nuts" */
export const joinWords = (words: string[]) => new Intl.ListFormat("en-GB").format(words);

export function formatPrice(price: number, currency: string | null) {
  try {
    return new Intl.NumberFormat("en", {
      style: "currency",
      currency: currency ?? "",
      currencyDisplay: "narrowSymbol",
      trailingZeroDisplay: "stripIfInteger",
    }).format(price);
  } catch {
    return String(price); // AI reads the currency from the menu, so it can be missing or wrong
  }
}

export function formatDistance(meters: number) {
  if (meters < 995) return `${Math.max(10, Math.round(meters / 10) * 10)} m`;
  return `${(meters / 1000).toFixed(meters < 99_950 ? 1 : 0)} km`;
}
