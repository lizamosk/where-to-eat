import { API_URL } from "@/lib/api";

/** Same-origin door to the API, so it needs no CORS and its address stays private. */
export async function POST(request: Request) {
  try {
    const response = await fetch(`${API_URL}/discover`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: await request.text(),
      cache: "no-store",
    });
    return new Response(response.body, {
      status: response.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch (error) {
    console.error("The API did not answer:", error);
    return Response.json({ error: "The search service did not answer" }, { status: 502 });
  }
}
