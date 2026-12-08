"use client";

import { useEffect } from "react";

/**
 * Moves the hero's layers a little with the pointer by setting `--mx` and `--my` (each from -1 to
 * 1) on the element with `targetId`. Touch screens and visitors who asked for reduced motion get
 * a still hero. Renders nothing.
 */
export function PointerParallax({ targetId }: { targetId: string }) {
  useEffect(() => {
    const target = document.getElementById(targetId);
    if (!target) return;
    const wantsStill = window.matchMedia(
      "(prefers-reduced-motion: reduce), (hover: none)",
    );
    if (wantsStill.matches) return;
    let frame = 0;
    function onMove(event: PointerEvent) {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const box = target!.getBoundingClientRect();
        const x = (event.clientX - box.left) / box.width - 0.5;
        const y = (event.clientY - box.top) / box.height - 0.5;
        target!.style.setProperty("--mx", (x * 2).toFixed(3));
        target!.style.setProperty("--my", (y * 2).toFixed(3));
      });
    }
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", onMove);
    };
  }, [targetId]);
  return null;
}
