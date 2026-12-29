import type { Position } from "./discover";
import { readStored, store } from "./storage";

export const LOCATION = "location"; // "yes" or "no", after the user answered

/** Browsers give the location only to HTTPS pages and localhost. */
export const canLocate = () => window.isSecureContext && "geolocation" in navigator;

export const mayLocate = () => canLocate() && readStored(LOCATION) === "yes";

/** Never stored or sent. null: no position. If the browser refuses, we don't ask again. */
export function locate(): Promise<Position | null> {
  return new Promise((resolve) =>
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => resolve({ latitude: coords.latitude, longitude: coords.longitude }),
      (error) => {
        if (error.code === error.PERMISSION_DENIED) store(LOCATION, "no");
        resolve(null);
      },
      { timeout: 10_000, maximumAge: 300_000 },
    ),
  );
}
