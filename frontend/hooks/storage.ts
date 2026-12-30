import { useMemo, useSyncExternalStore } from "react";
import { parseList, readStored, RECENT_SEARCHES, type SavedSearch, subscribe } from "@/lib/storage";

/** undefined = not known yet: the server and the first render can't see the browser's storage. */
export function useStored(key: string) {
  return useSyncExternalStore<string | null | undefined>(
    subscribe,
    () => readStored(key),
    () => undefined,
  );
}

export function useRecentSearches() {
  const raw = useStored(RECENT_SEARCHES);
  return useMemo(() => (raw === undefined ? undefined : parseList<SavedSearch>(raw)), [raw]);
}
