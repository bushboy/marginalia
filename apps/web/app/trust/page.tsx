import { TrustBoard, type TrustReport } from "@/components/TrustBoard";
import report from "@/data/trust-latest.json";

export default function TrustPage() {
  return (
    <main className="trust">
      <TrustBoard report={report as TrustReport} />
    </main>
  );
}
