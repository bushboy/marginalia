import Link from "next/link";
import { AgentStatus } from "@/components/AgentStatus";
import { SampleSessionLink } from "@/components/SampleSessionLink";

export default function Home() {
  return (
    <main className="home">
      <h1>Your words, kept.</h1>
      <p className="lede">
        An agent for a solo psychology practice. It turns handwritten session
        notes and a dictated recap into a signed record, then prepares you for
        the next session.
      </p>
      <div className="home-actions">
        <SampleSessionLink />
        <Link className="button secondary" href="/capture">
          Upload a note and a voice file
        </Link>
      </div>
      <AgentStatus />
    </main>
  );
}
