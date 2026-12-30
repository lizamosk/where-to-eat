import type { PriceRange } from "./filters";
import text, { fill, plural } from "./text";

export const dishCount = (count: number) => plural(text.units.dishes, count);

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

export function formatPriceRange({ minCents, maxCents }: PriceRange, currency: string | null) {
  const min = minCents == null ? null : formatPrice(minCents, currency);
  const max = maxCents == null ? null : formatPrice(maxCents, currency);
  if (min && max) return fill(text.filters.between, { min, max });
  if (min) return fill(text.filters.from, { price: min });
  return max ? fill(text.filters.upTo, { price: max }) : text.filters.anyPrice;
}

export function formatDistance(meters: number) {
  if (meters < 995) return fill(text.units.meters, { count: Math.max(10, Math.round(meters / 10) * 10) });
  return fill(text.units.kilometers, { count: (meters / 1000).toFixed(meters < 99_950 ? 1 : 0) });
}

export function formatDate(at: number) {
  const date = new Date(at);
  const time = date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const daysAgo = (new Date().setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 86_400_000;
  if (daysAgo < 1) return fill(text.units.today, { time });
  if (daysAgo < 1.5) return fill(text.units.yesterday, { time });
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "long" });
}
