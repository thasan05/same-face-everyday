import { NextRequest, NextResponse } from "next/server";
import { listPublicPhotos } from "@/lib/archive-store";

export async function GET(req: NextRequest) {
  const sp = req.nextUrl.searchParams;
  const year = sp.get("year") ? Number(sp.get("year")) : null;
  const month = sp.get("month") ? Number(sp.get("month")) : null;
  const search = sp.get("q");
  const photos = await listPublicPhotos({
    year: year && !Number.isNaN(year) ? year : null,
    month: month && !Number.isNaN(month) ? month : null,
    search,
  });
  return NextResponse.json({ photos, count: photos.length }, { headers: { "Cache-Control": "public, s-maxage=60, stale-while-revalidate=300" } });
}
