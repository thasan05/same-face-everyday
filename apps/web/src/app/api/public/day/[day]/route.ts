import { NextRequest, NextResponse } from "next/server";
import { getPublicPhotoByDay } from "@/lib/archive-store";

export async function GET(
  _req: NextRequest,
  context: { params: Promise<{ day: string }> }
) {
  const { day } = await context.params;
  const dayNum = Number(day);
  if (!Number.isInteger(dayNum) || dayNum < 1) {
    return NextResponse.json({ error: "Invalid day number" }, { status: 400 });
  }
  const detail = await getPublicPhotoByDay(dayNum);
  if (!detail) {
    return NextResponse.json({ error: "Photograph not found" }, { status: 404 });
  }
  return NextResponse.json(detail, { headers: { "Cache-Control": "public, s-maxage=60, stale-while-revalidate=300" } });
}
