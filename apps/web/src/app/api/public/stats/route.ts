import { NextResponse } from "next/server";
import { getArchiveStats, listCompositeArtifacts } from "@/lib/archive-store";

export async function GET() {
  const [stats, composites] = await Promise.all([getArchiveStats(), listCompositeArtifacts()]);
  return NextResponse.json({ stats, composites });
}
