import { PortraitWallCanvas } from "@/components/PortraitWallCanvas";
import { listPublicPhotos } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function WallPage() {
  const photos = await listPublicPhotos();
  return <PortraitWallCanvas photos={photos} />;
}
