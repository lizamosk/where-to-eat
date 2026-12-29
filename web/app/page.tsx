import { connection } from "next/server";
import Search from "@/components/Search";
import { loadCities } from "@/lib/api";

export default async function Home() {
  await connection(); // rendered on the server for every visit
  return <Search cities={await loadCities()} />;
}
