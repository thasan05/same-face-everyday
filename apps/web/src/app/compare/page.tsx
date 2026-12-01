import { ComparisonStudio } from "@/components/ComparisonStudio";
import { listPublicPhotos } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function ComparePage({
  searchParams,
}: {
  searchParams: Promise<{ a?: string; b?: string }>;
}) {
  const sp = await searchParams;
  const photos = await listPublicPhotos();
  const firstDay = photos[0]?.dayNumber ?? 1;
  const lastDay = photos[photos.length - 1]?.dayNumber ?? 1;
  const initialA = sp.a && Number(sp.a) >= 1 ? Number(sp.a) : firstDay;
  const initialB = sp.b && Number(sp.b) >= 1 ? Number(sp.b) : lastDay;

  return <ComparisonStudio photos={photos} initialA={initialA} initialB={initialB} />;
}
