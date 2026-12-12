import { Suspense } from "react";
import { PhoneCaptureGate } from "@/components/PhoneCapture";

export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={<main className="phone-capture"><h1>Use your phone</h1></main>}>
      <PhoneCaptureGate />
    </Suspense>
  );
}
