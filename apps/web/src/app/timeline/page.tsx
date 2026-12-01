import { TimelineScrubber } from "@/components/TimelineScrubber";
import { listPublicPhotos } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function TimelinePage() {
  const photos = await listPublicPhotos();
  return <TimelineScrubber photos={photos} />;
}
