"use client";
import { useMemo, useSyncExternalStore } from "react";
import type { Answer, Query } from "./discover";

export type Saved = Query & { id: string; at: number; located: boolean; answer: Answer };

const RECENT = "searches"; // a new name when the saved answers change, so old ones are not opened
const LIMIT = 20;
const listeners = new Set<() => void>();

export function readStored(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null; // storage is blocked in this browser
  }
}

export function store(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    return false; // blocked or full
  }
  listeners.forEach((listener) => listener());
  return true;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** undefined = not known yet: the server and the first render can't see the browser's storage. */
export function useStored(key: string) {
  return useSyncExternalStore<string | null | undefined>(
    subscribe,
    () => readStored(key),
    () => undefined,
  );
}

function parse(raw: string | null): Saved[] {
  try {
    return JSON.parse(raw ?? "[]");
  } catch {
    return [];
  }
}

export function useRecent() {
  const raw = useStored(RECENT);
  return useMemo(() => (raw === undefined ? undefined : parse(raw)), [raw]);
}

export function remember(query: Query, answer: Answer, located: boolean): Saved {
  const at = Date.now();
  const saved = { ...query, id: at.toString(36), at, located, answer };
  const same = (old: Saved) => old.city === query.city && old.dish.toLowerCase() === query.dish.toLowerCase();
  const list = [saved, ...parse(readStored(RECENT)).filter((old) => !same(old))].slice(0, LIMIT);
  while (list.length && !store(RECENT, JSON.stringify(list))) list.pop(); // full: drop the oldest
  return saved;
}

/** Its place in the list stays. */
export function update(id: string, answer: Answer, located: boolean) {
  const list = parse(readStored(RECENT));
  const index = list.findIndex((search) => search.id === id);
  if (index < 0) return; // replaced by a newer search, or dropped
  list[index] = { ...list[index], answer, located };
  while (!store(RECENT, JSON.stringify(list)) && list.length > index + 1) list.pop(); // full: drop older ones
}

export function formatDate(at: number) {
  const date = new Date(at);
  const time = date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const daysAgo = (new Date().setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 86_400_000;
  if (daysAgo < 1) return `today, ${time}`;
  if (daysAgo < 1.5) return `yesterday, ${time}`;
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "long" });
}
