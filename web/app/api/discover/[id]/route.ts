import { proxy } from "@/lib/api";

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

/** News of a running search. */
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!UUID.test(id)) return Response.json({ error: "No such search" }, { status: 404 }); // it goes into a URL
  return proxy(`/discover/${id}`);
}
