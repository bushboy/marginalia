import { CaptureDesk } from "@/components/CaptureDesk";

export default function CapturePage() {
  return (
    <main className="capture">
      <h1>Session sources</h1>
      <p className="lede">
        Upload a handwritten note and a voice file, or use the samples. Confirm
        each reading before it is used. Photos and audio are not kept.
      </p>
      <CaptureDesk />
    </main>
  );
}
