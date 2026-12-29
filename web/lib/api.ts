import { type City, VALENCIA } from "./cities";

const API_URL = process.env.API_URL ?? "http://127.0.0.1:5001";

/** The cities we can search, for the server's render. Without the API the page still opens, with one city. */
export async function loadCities(): Promise<City[]> {
  try {
    const response = await fetch(`${API_URL}/cities`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (response.ok) return await response.json();
    console.error("No cities from the Flask API:", response.status);
  } catch (error) {
    console.error("No cities from the Flask API:", error);
  }
  return [VALENCIA];
}

/** Same-origin door to the Flask API, so it needs no CORS and its address stays private. */
export async function proxy(path: string, init?: RequestInit) {
  try {
    const response = await fetch(`${API_URL}${path}`, { ...init, cache: "no-store" });
    return new Response(response.body, {
      status: response.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch (error) {
    console.error("The Flask API did not answer:", error);
    return Response.json({ error: "The search service did not answer" }, { status: 502 });
  }
}
