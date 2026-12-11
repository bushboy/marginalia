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
      <h1>Session sources</h1>
      <p className="lede">
        Upload a handwritten note and a voice file, or use the samples. Confirm
        each reading, then create the draft. Photos and audio are not kept.
      </p>
      <CaptureDesk appointmentId={appointmentId} />
    </main>
  );
}
