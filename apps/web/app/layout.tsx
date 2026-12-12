import type { Metadata } from "next";
import { Caveat, Fraunces, Inter } from "next/font/google";
import { AgentActivity } from "@/components/AgentActivity";
import { DemoBanner } from "@/components/DemoBanner";
import { FeatureFlags } from "@/components/FeatureFlags";
import { PracticeFrame } from "@/components/PracticeFrame";
import "../styles/tokens.css";
import "./globals.css";

const fraunces = Fraunces({
  subsets: ["latin"],
  weight: ["500", "600"],
  variable: "--font-fraunces",
});

const inter = Inter({
  subsets: ["latin"],
  weight: ["400", "600"],
  variable: "--font-inter",
});

const caveat = Caveat({
  subsets: ["latin"],
  weight: ["500", "600"],
  variable: "--font-caveat",
});

export const metadata: Metadata = {
  title: "Marginalia",
  description:
    "Your words, kept. Draft and sign session notes from your own handwriting and dictation.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${fraunces.variable} ${inter.variable} ${caveat.variable}`}
    >
      <body>
        <DemoBanner />
        <FeatureFlags>
          <AgentActivity>
            <PracticeFrame>{children}</PracticeFrame>
          </AgentActivity>
        </FeatureFlags>
      </body>
    </html>
  );
}
