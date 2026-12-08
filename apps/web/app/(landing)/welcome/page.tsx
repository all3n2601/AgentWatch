import Link from "next/link";
import { ConnectSection } from "@/components/landing/connect-section";
import { Hero } from "@/components/landing/hero";
import { JourneySection } from "@/components/landing/journey-section";
import { PrinciplesSection } from "@/components/landing/principles-section";
import { WaitSection } from "@/components/landing/wait-section";
import { ThemeToggle } from "@/components/theme-toggle";

/**
 * What a visitor without a session sees at `/` (proxy.ts serves it there) and at `/welcome`.
 * Static: it reads nothing from the worker and shows no recorded data.
 */
export default function WelcomePage() {
  return (
    <>
      <a href="#main" className="lv-skip">
        Skip to content
      </a>
      <div className="lv-header">
        <Link href="/" className="lv-brand" aria-label="AgentWatch home">
          {/* eslint-disable-next-line @next/next/no-img-element -- a 34px static SVG */}
          <img src="/brand/agentwatch-icon-dark.svg" alt="" />
          AgentWatch
        </Link>
        <div className="lv-header-end">
          <ThemeToggle
            compact
            className="h-11 w-11 rounded-full border-[var(--lv-button-edge)] bg-transparent text-[var(--lv-ink)] hover:border-[var(--lv-green)] hover:text-[var(--lv-ink)]"
          />
          <Link href="/login" className="lv-button">
            Sign in
          </Link>
        </div>
      </div>
      <Hero />
      <main id="main" data-landing>
        <WaitSection />
        <JourneySection />
        <PrinciplesSection />
        <ConnectSection />
      </main>
      <footer className="lv-footer">
        <span>
          Accounts are created by your enterprise administrator, so there is no
          sign-up form.
        </span>
        <Link href="/login">Sign in</Link>
      </footer>
    </>
  );
}
