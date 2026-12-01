import { ArchiveExplorer } from "@/components/ArchiveExplorer";
import { listPublicPhotos } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function ArchivePage() {
  const photos = await listPublicPhotos();
  return <ArchiveExplorer photos={photos} />;
}
