import { ClientTimeline } from "@/components/ClientTimeline";

export const instant = false;

export default async function ClientPage({
  params,
}: {
  params: Promise<{ clientId: string }>;
}) {
  const { clientId } = await params;
  return (
    <main className="client-page">
      <h1>Timeline</h1>
      <ClientTimeline clientId={clientId} />
    </main>
  );
}
