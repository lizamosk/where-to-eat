import type { Position } from "./discover";
import { readStored, writeStored } from "./storage";

export const LOCATION_ANSWER = "location"; // "yes" or "no", after the user answered

/** Browsers give the location only to HTTPS pages and localhost. */
export const canLocate = () => window.isSecureContext && "geolocation" in navigator;

export const mayLocate = () => canLocate() && readStored(LOCATION_ANSWER) === "yes";

/** Never stored or sent. null: no position. If the browser refuses, we don't ask again. */
export function locate(): Promise<Position | null> {
  return new Promise((resolve) =>
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => resolve({ latitude: coords.latitude, longitude: coords.longitude }),
      (error) => {
        if (error.code === error.PERMISSION_DENIED) writeStored(LOCATION_ANSWER, "no");
        resolve(null);
      },
      { timeout: 10_000, maximumAge: 300_000 },
    ),
  );
}
