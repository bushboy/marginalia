import { CaptureDesk } from "@/components/CaptureDesk";

export const instant = false;

export default async function AppointmentCapturePage({
  params,
}: {
  params: Promise<{ appointmentId: string }>;
}) {
  const { appointmentId } = await params;
  return (
    <main className="capture">
      <CaptureDesk appointmentId={appointmentId} />
    </main>
  );
}
