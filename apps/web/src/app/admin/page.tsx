import { AdminConsole, AdminLoginForm } from "@/components/AdminConsole";
import { getAdminSession } from "@/lib/admin-auth";
import { getAdminOverview } from "@/lib/archive-store";

export const dynamic = "force-dynamic";

export default async function AdminPage() {
  const session = await getAdminSession();
  if (!session) {
    return <AdminLoginForm isProd={Boolean(process.env.VERCEL || process.env.ADMIN_PASSPHRASE)} />;
  }
  const overview = await getAdminOverview();
  return <AdminConsole initialData={overview} />;
}
