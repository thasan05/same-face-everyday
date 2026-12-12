import { NextRequest, NextResponse } from "next/server";
import { afterAdminPhotoChange } from "@/lib/admin-actions";
import { requireAdminSession } from "@/lib/admin-auth";
import { createManualAdminPhoto } from "@/lib/archive-store";
import { assertDecodableImage } from "@/lib/image-sanitize";

export async function POST(req: NextRequest) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const form = await req.formData();
  const dayNumber = Number(form.get("dayNumber"));
  const captureDate = String(form.get("captureDate") ?? "").trim();
  const caption = String(form.get("caption") ?? "").trim();
  const file = form.get("file");

  if (!Number.isInteger(dayNumber) || dayNumber < 1 || !/^\d{4}-\d{2}-\d{2}$/.test(captureDate)) {
    return NextResponse.json({ error: "Valid dayNumber and YYYY-MM-DD captureDate are required" }, { status: 400 });
  }
  if (!(file instanceof File) || file.size === 0) {
    return NextResponse.json({ error: "A photograph file is required" }, { status: 400 });
  }

  const buffer = Buffer.from(await file.arrayBuffer());
  try {
    await assertDecodableImage(buffer);
  } catch {
    return NextResponse.json({ error: "The file is not a readable image" }, { status: 400 });
  }
  let created: { id: string; instagramMediaId: string };
  try {
    created = await createManualAdminPhoto({
      dayNumber,
      captureDate,
      caption: caption || `Day ${dayNumber}, ${captureDate}`,
      imageBytes: buffer,
      actor: auth.actor,
    });
  } catch (err) {
    return NextResponse.json({ error: err instanceof Error ? err.message : "Manual upload failed" }, { status: 500 });
  }
  const followUp = await afterAdminPhotoChange(created.instagramMediaId, "published", auth.actor);

  return NextResponse.json({ ok: true, ...created, followUp }, { status: 201 });
}
