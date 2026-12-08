import Link from "next/link";
import { Campus } from "./campus";
import { Foreground } from "./foreground";
import { PointerParallax } from "./pointer-parallax";
import { RidgeFar } from "./ridge-far";
import { RidgeMid } from "./ridge-mid";

export const HERO_ID = "lv-hero";

/**
 * The first screen: a night campus drawn in four layers that follow the pointer and part as the
 * page scrolls. Decorative; the headline and the two links carry all the meaning.
 */
export function Hero() {
  return (
    <header id={HERO_ID} className="lv-hero">
      <PointerParallax targetId={HERO_ID} />
      <div className="lv-stars" aria-hidden />
      <div className="lv-glow" aria-hidden />
      <div className="lv-layer" data-layer="far">
        <RidgeFar />
      </div>
      <div className="lv-layer" data-layer="mid">
        <RidgeMid />
      </div>
      <div className="lv-layer" data-layer="campus">
        <Campus />
      </div>
      <div className="lv-mist" aria-hidden />
      <div className="lv-layer" data-layer="fore">
        <Foreground />
      </div>
      <div className="lv-hero-copy">
        <h1 className="lv-title">
          See where your agent&apos;s time actually goes.
        </h1>
        <p className="lv-lede">
          AgentWatch records each step of an agent run and separates waiting
          from working, so you fix the real bottleneck.
        </p>
        <div className="lv-actions">
          <Link href="/login" className="lv-button" data-primary>
            Sign in
          </Link>
          <a href="#measure" className="lv-button">
            How it measures
          </a>
        </div>
      </div>
      <a
        href="#lv-wait-title"
        className="lv-cue"
        aria-label="Scroll to the next section"
      >
        Scroll
        <i aria-hidden />
      </a>
    </header>
  );
}
