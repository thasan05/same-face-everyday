import { NextResponse } from "next/server";
import { requireAdminSession } from "@/lib/admin-auth";
import { getAdminOverview } from "@/lib/archive-store";

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const overview = await getAdminOverview();
  return NextResponse.json(overview);
}
