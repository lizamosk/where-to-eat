import { type City, VALENCIA } from "./cities";

export const API_URL = process.env.API_URL ?? "http://127.0.0.1:5001";

/** The cities we can search, for the server's render. Without the API the page still opens, with one city. */
export async function loadCities(): Promise<City[]> {
  try {
    const response = await fetch(`${API_URL}/cities`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (response.ok) return await response.json();
    console.error("No cities from the API:", response.status);
  } catch (error) {
    console.error("No cities from the API:", error);
  }
  return [VALENCIA];
}
