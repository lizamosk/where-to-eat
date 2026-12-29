import { proxy } from "@/lib/api";

export const maxDuration = 60; // AI reads the dish name before the first answer

export async function POST(request: Request) {
  return proxy("/discover", { method: "POST", headers: { "Content-Type": "application/json" }, body: await request.text() });
}
