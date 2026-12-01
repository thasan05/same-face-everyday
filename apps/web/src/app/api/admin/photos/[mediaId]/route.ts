import { NextRequest, NextResponse } from "next/server";
import { requireAdminSession } from "@/lib/admin-auth";
import { applyAdminPhotoUpdate } from "@/lib/archive-store";

export async function PATCH(
  req: NextRequest,
  context: { params: Promise<{ mediaId: string }> }
) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const { mediaId } = await context.params;
  const body = (await req.json()) as {
    dayNumber?: number | null;
    captureDate?: string | null;
    correctedCaption?: string | null;
    publicationStatus?: "pending" | "published" | "hidden" | "archived";
    verificationStatus?: "verified" | "conflict" | "needs_review";
    reason?: string;
  };

  const ok = await applyAdminPhotoUpdate(mediaId, {
    ...body,
    actor: auth.actor,
  });
  if (!ok) {
    return NextResponse.json({ error: "Photo not found" }, { status: 404 });
  }
  return NextResponse.json({ ok: true });
}
