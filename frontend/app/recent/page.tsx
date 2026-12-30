import type { Metadata } from "next";
import text from "@/lib/text";
import RecentSearches from "@/views/RecentSearches";

export const metadata: Metadata = { title: text.recent.title };

export default function RecentSearchesPage() {
  return <RecentSearches />;
}
