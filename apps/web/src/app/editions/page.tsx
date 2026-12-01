import { redirect } from "next/navigation";
import { getArchiveStats } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function EditionsIndexPage() {
  const stats = await getArchiveStats();
  const latestYear = stats.editions[stats.editions.length - 1] ?? 2026;
  redirect(`/editions/${latestYear}`);
}
