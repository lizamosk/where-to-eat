import { Allergen } from "./api-types";
import { allDishes, byDistance, type Dish, isBestMatch, type Place, servesSearchedDish } from "./discover";
import { parseList } from "./storage";

export const allergenValues = Object.values(Allergen);

export type PriceRange = { minCents: number | null; maxCents: number | null };
export type PriceStep = { minCents: number; maxCents: number };
export type Filters = PriceRange & { excluded: string[]; bestOnly: boolean; includeUnpriced: boolean };
export const NO_FILTERS: Filters = {
  excluded: [],
  bestOnly: false,
  minCents: null,
  maxCents: null,
  includeUnpriced: true,
};

function passesFilters(dish: Dish, { excluded, bestOnly, minCents, maxCents, includeUnpriced }: Filters) {
  // A dish that was not checked is hidden too: we can't say it is safe
  if (excluded.length && (!dish.allergens || dish.allergens.some((food) => excluded.includes(food)))) return false;
  if (bestOnly && !isBestMatch(dish)) return false;
  if (dish.price_cents == null) return includeUnpriced;
  return dish.price_cents >= (minCents ?? 0) && dish.price_cents <= (maxCents ?? Infinity);
}

function matchRank(place: Place) {
  if (isBestMatch(place.dishes[0])) return 0;
  return servesSearchedDish(place) ? 1 : 2;
}

/** The best match first, then the closest one. Without distances, the API's order stays. */
export function findPlaces(places: Place[], filters: Filters) {
  const found = places
    .map((place) => ({ ...place, dishes: place.dishes.filter((dish) => passesFilters(dish, filters)) }))
    .filter((place) => place.dishes.length > 0);
  return byDistance(found).sort((a, b) => matchRank(a) - matchRank(b));
}

/** Foods can be an allergy: they stay excluded if removing the other filters is enough to see a dish. */
export function relaxFilters(places: Place[], { excluded }: Filters): Filters {
  const onlyFoods = { ...NO_FILTERS, excluded };
  return findPlaces(places, onlyFoods).length ? onlyFoods : NO_FILTERS;
}

export const uncheckedCount = (places: Place[], excluded: string[]) =>
  excluded.length ? allDishes(places).filter((dish) => !dish.allergens).length : 0;

/**
 * Where the slider can stop: only at prices of these dishes, so one expensive menu does not stretch it.
 * The highest price is rounded up to a whole one. The lowest is exact: rounded up, it would hide its own dish.
 */
export function priceSteps(places: Place[]): PriceStep[] {
  const prices = allDishes(places)
    .flatMap((dish) => dish.price_cents ?? [])
    .sort((a, b) => a - b);
  const steps = new Map<number, number>();
  for (const cents of prices) {
    const maxCents = Math.ceil(cents / 100) * 100;
    if (!steps.has(maxCents)) steps.set(maxCents, cents);
  }
  return [...steps].map(([maxCents, minCents]) => ({ minCents, maxCents }));
}

export function parseExcluded(raw: string | null | undefined) {
  const stored = parseList(raw);
  return allergenValues.filter((food) => stored.includes(food));
}
