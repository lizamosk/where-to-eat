import { connection } from "next/server";
import { loadCities } from "@/lib/api";
import Search from "@/views/Search";

export default async function SearchPage() {
  await connection(); // rendered on the server for every visit
  return <Search cities={await loadCities()} />;
}
