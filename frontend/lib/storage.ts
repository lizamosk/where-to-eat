import type { Answer, Query } from "./discover";

export type SavedSearch = Query & { id: string; at: number; located: boolean; answer: Answer };

export const RECENT_SEARCHES = "searches"; // a new name when the saved answers change, so old ones are not opened
const MAX_SEARCHES = 20;
const listeners = new Set<() => void>();

export function readStored(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null; // storage is blocked in this browser
  }
}

export function writeStored(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    return false; // blocked or full
  }
  listeners.forEach((listener) => listener());
  return true;
}

export function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function parseList<T>(raw: string | null | undefined): T[] {
  try {
    const stored: unknown = JSON.parse(raw ?? "[]");
    return Array.isArray(stored) ? stored : [];
  } catch {
    return [];
  }
}

const readSearches = () => parseList<SavedSearch>(readStored(RECENT_SEARCHES));

export function saveSearch(query: Query, answer: Answer, located: boolean): SavedSearch {
  const at = Date.now();
  const saved = { ...query, id: at.toString(36), at, located, answer };
  const isSameSearch = (old: SavedSearch) =>
    old.city === query.city && old.dish.toLowerCase() === query.dish.toLowerCase();
  const searches = [saved, ...readSearches().filter((old) => !isSameSearch(old))].slice(0, MAX_SEARCHES);
  while (searches.length && !writeStored(RECENT_SEARCHES, JSON.stringify(searches))) searches.pop(); // full: drop the oldest
  return saved;
}

export function updateSearch(id: string, answer: Answer, located: boolean) {
  const searches = readSearches();
  const index = searches.findIndex((search) => search.id === id);
  if (index < 0) return; // replaced by a newer search, or dropped
  searches[index] = { ...searches[index], answer, located };
  while (!writeStored(RECENT_SEARCHES, JSON.stringify(searches)) && searches.length > index + 1) searches.pop(); // full: drop older ones
}
