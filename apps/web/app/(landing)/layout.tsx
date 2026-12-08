import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./landing.css";

export const metadata: Metadata = {
  title: "See where your agent's time goes",
  description:
    "AgentWatch records each step of an agent run and keeps queue wait, execution time and unmeasured time apart.",
};

/** The landing page stands alone: no workspace navigation, and its own night colours. */
export default function LandingLayout({ children }: { children: ReactNode }) {
  return <div className="lv">{children}</div>;
}
