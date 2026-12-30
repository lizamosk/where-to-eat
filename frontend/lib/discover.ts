import type { components } from "./api-types";
import text from "./text";

type Api = components["schemas"];
type WithDistance = { distance_m?: number }; // counted here, not by the API
export type Dish = Api["DishAnswer"];
export type Place = Api["PlaceAnswer"] & WithDistance;
export type MaybePlace = Api["MaybeAnswer"] & WithDistance;
export type Answer = Omit<Api["SearchResponse"], "places" | "maybe"> & { places: Place[]; maybe: MaybePlace[] };
export type Query = Api["SearchRequest"];
export type Position = Api["Coordinates"];

export async function discover(query: Query): Promise<Answer> {
  const response = await fetch("/api/discover", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(query),
  }).catch(() => null);
  const answer = await response?.json().catch(() => null);
  if (response?.ok && answer) return answer;
  if (response?.status === 429) throw new Error(text.errors.limit);
  if (response?.status === 400 && answer?.error) throw new Error(answer.error);
  throw new Error(text.errors.service);
}

/** Haversine. */
export function metersBetween(from: Position, to: Position) {
  const rad = Math.PI / 180;
  const a =
    Math.sin(((to.latitude - from.latitude) * rad) / 2) ** 2 +
    Math.cos(from.latitude * rad) *
      Math.cos(to.latitude * rad) *
      Math.sin(((to.longitude - from.longitude) * rad) / 2) ** 2;
  return Math.round(2 * 6_371_000 * Math.asin(Math.sqrt(a)));
}

export function withDistances(answer: Answer, here: Position | null): Answer {
  const measured = <T extends Api["MaybeAnswer"]>(place: T) => ({
    ...place,
    distance_m: here ? metersBetween(here, place.location) : undefined,
  });
  return { ...answer, places: answer.places.map(measured), maybe: answer.maybe.map(measured) };
}

export function byDistance<T extends WithDistance>(places: T[]) {
  return [...places].sort((a, b) => (a.distance_m ?? 0) - (b.distance_m ?? 0));
}

/** All words of the search are in the name. */
export const isBestMatch = (dish: Dish) => dish.match === "exact";

/** Not only a dish like it. A match we don't know is not one. */
export const isSearchedDish = (dish: Dish) => isBestMatch(dish) || dish.match === "similar";

/** The API sorts the dishes of a place, best first. */
export const servesSearchedDish = ({ dishes: [topDish] }: Place) => isSearchedDish(topDish);

export const allDishes = (places: Place[]) => places.flatMap((place) => place.dishes);

const lettersOnly = (words: string) =>
  words
    .normalize("NFKD")
    .replace(/[^\p{L}\p{N}]/gu, "")
    .toLowerCase();

/** What to say to the waiter. */
export const originalName = ({ name, name_original }: Dish) =>
  lettersOnly(name_original) !== lettersOnly(name) ? name_original : null;

const singular = (word: string) => lettersOnly(word).replace(/s$/, "");

export function boldWords(ingredients: string, search: string) {
  const searched = search.split(/\s+/).map(singular).filter(Boolean);
  return ingredients
    .split(/([\p{L}\p{M}\p{N}]+)/u)
    .map((part) => ({ text: part, bold: searched.includes(singular(part)) }));
}
