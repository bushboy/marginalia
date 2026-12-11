import { PrepBrief } from "@/components/PrepBrief";

export const instant = false;

export default async function PrepPage({
  params,
}: {
  params: Promise<{ appointmentId: string }>;
}) {
  const { appointmentId } = await params;
  return (
    <main className="prep-page">
      <h1>Prep brief</h1>
      <p className="lede">Built only from signed notes. Each point links back to the note it came from.</p>
      <PrepBrief appointmentId={appointmentId} />
    </main>
  );
}
