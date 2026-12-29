import type { Position } from "./discover";
import { readStored, store } from "./storage";

export const LOCATION = "location"; // "yes" or "no", after the user answered

/** Browsers give the location only to HTTPS pages and localhost. */
export const canLocate = () => window.isSecureContext && "geolocation" in navigator;

export const mayLocate = () => canLocate() && readStored(LOCATION) === "yes";

let last: Position | null = null; // only in memory: never stored or sent
export const lastPosition = () => last;
export const forgetPosition = () => void (last = null);

/** null: no position. If the browser refuses, we don't ask again. */
export function locate(): Promise<Position | null> {
  return new Promise((resolve) =>
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => resolve((last = { lat: coords.latitude, lng: coords.longitude })),
      (error) => {
        if (error.code === error.PERMISSION_DENIED) store(LOCATION, "no");
        resolve(null);
      },
      { timeout: 10_000, maximumAge: 300_000 },
    ),
  );
}
