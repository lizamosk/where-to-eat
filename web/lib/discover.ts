import { allergenValues, type components } from "./api-types";

type Api = components["schemas"];
type Located = { distance_m?: number }; // counted here, not by the API
export type Dish = Api["DishAnswer"];
export type Place = Api["PlaceAnswer"] & Located;
export type Maybe = Api["MaybeAnswer"] & Located;
export type Answer = Omit<Api["SearchResponse"], "places" | "maybe"> & { places: Place[]; maybe: Maybe[] };
export type Query = Api["SearchRequest"];
export type Position = Api["Coordinates"];

export const SERVICE_ERROR = "The search service did not answer. Check your connection and try again.";

export async function discover(query: Query): Promise<Answer> {
  const response = await fetch("/api/discover", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(query),
  }).catch(() => null);
  const answer = await response?.json().catch(() => null);
  if (response?.ok && answer) return answer;
  if (response?.status === 429) throw new Error("The search limit is used up. Your recent searches still open.");
  if (response?.status === 400 && answer?.error) throw new Error(answer.error);
  throw new Error(SERVICE_ERROR);
}

/** Whole metres between two points on the globe (haversine). */
export function metres(from: Position, to: Position) {
  const rad = Math.PI / 180;
  const a =
    Math.sin(((to.latitude - from.latitude) * rad) / 2) ** 2 +
    Math.cos(from.latitude * rad) * Math.cos(to.latitude * rad) * Math.sin(((to.longitude - from.longitude) * rad) / 2) ** 2;
  return Math.round(2 * 6_371_000 * Math.asin(Math.sqrt(a)));
}

/** Without a position: without distances. */
export function withDistances(answer: Answer, here: Position | null): Answer {
  const measured = <T extends Api["MaybeAnswer"]>(place: T) => ({ ...place, distance_m: here ? metres(here, place.location) : undefined });
  return { ...answer, places: answer.places.map(measured), maybe: answer.maybe.map(measured) };
}

export function byDistance<T extends Located>(places: T[]) {
  return [...places].sort((a, b) => (a.distance_m ?? 0) - (b.distance_m ?? 0));
}

/** A match we don't know is not a real one. */
export const isReal = ({ dish }: { dish: Dish }) => dish.match === "exact" || dish.match === "similar";

/** One row per dish: real matches first, then similar dishes. Inside each, closest first or the API's order. */
export function toRows({ places }: Answer, located: boolean) {
  const rows = (located ? byDistance(places) : places).flatMap((place) => place.dishes.map((dish) => ({ dish, place })));
  return [...rows.filter(isReal), ...rows.filter((row) => !isReal(row))];
}
export type Row = ReturnType<typeof toRows>[number];

/** The stored choice. Anything unknown or broken is ignored. */
export function parseExcluded(raw: string | null | undefined) {
  try {
    const stored: unknown = JSON.parse(raw ?? "[]");
    return Array.isArray(stored) ? allergenValues.filter((food) => stored.includes(food)) : [];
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
export const originalName = ({ name, name_original }: Dish) => (plain(name_original) !== plain(name) ? name_original : null);

export const dishCount = (count: number) => `${count} ${count === 1 ? "dish" : "dishes"}`;

/** "gluten, milk and nuts" */
export const joinWords = (words: string[]) => new Intl.ListFormat("en-GB").format(words);

export function formatPrice(cents: number, currency: string | null) {
  try {
    return new Intl.NumberFormat("en", {
      style: "currency",
      currency: currency ?? "",
      currencyDisplay: "narrowSymbol",
      trailingZeroDisplay: "stripIfInteger",
    }).format(cents / 100);
  } catch {
    return String(cents / 100); // AI reads the currency from the menu, so it can be missing or wrong
  }
}

export function formatDistance(meters: number) {
  if (meters < 995) return `${Math.max(10, Math.round(meters / 10) * 10)} m`;
  return `${(meters / 1000).toFixed(meters < 99_950 ? 1 : 0)} km`;
}
