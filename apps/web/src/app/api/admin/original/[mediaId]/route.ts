import { NextResponse } from "next/server";
import { requireAdminSession } from "@/lib/admin-auth";
import { readOriginalForAdmin } from "@/lib/archive-store";

/** Admin-only preview of a private original (for photos that have no public copy). */
export async function GET(_req: Request, context: { params: Promise<{ mediaId: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { mediaId } = await context.params;
  const found = await readOriginalForAdmin(mediaId);
  if (!found) {
    return NextResponse.json({ error: "Original not found" }, { status: 404 });
  }
  return new NextResponse(new Uint8Array(found.bytes), {
    status: 200,
    headers: {
      "Content-Type": found.contentType,
      "Cache-Control": "private, no-store",
    },
  });
}
