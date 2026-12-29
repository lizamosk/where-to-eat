import type { Metadata } from "next";
import Recent from "@/components/Recent";

export const metadata: Metadata = { title: "Recent searches | Where to Eat" };

export default function RecentPage() {
  return <Recent />;
}
