import { PhoneHandoff } from "@/components/PhoneHandoff";
import { ScheduleBoard } from "@/components/ScheduleBoard";
import { TrustLink } from "@/components/TrustBoard";

export default function Home() {
  return (
    <main className="home">
      <div className="hero">
        <div className="hero-copy">
          <h1>Your words, kept.</h1>
          <p className="lede">
            An agent for a solo psychology practice. It turns handwritten session
            notes and a dictated recap into a signed record, then prepares you for
            the next session.
          </p>
          <div className="sage-rule" aria-hidden="true" />
          <div className="home-actions">
            <a className="button secondary" href="#schedule">
              Explore the practice
            </a>
            <TrustLink className="button secondary" />
          </div>
        </div>
        <img className="serval" src="/brand/marginalia-profile-serval.png" alt="" />
      </div>
      <PhoneHandoff />
      <ScheduleBoard />
    </main>
  );
}
