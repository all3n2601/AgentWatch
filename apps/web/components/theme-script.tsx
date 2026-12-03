"use client";

import { useLayoutEffect } from "react";
import { InlineScript } from "@/components/inline-script";
import {
  applyThemePreference,
  readStoredThemePreference,
  THEME_INIT_SCRIPT,
} from "@/lib/theme";

/**
 * Applies the stored theme before the first paint. On a normal load the inline script does it
 * while the head is parsed. When the browser renders the root layout itself (a not-found or
 * error page thrown while streaming), React resets `<html>` to the server's default class and
 * no script runs, so the layout effect applies the stored theme again before that paint.
 */
export function ThemeScript() {
  useLayoutEffect(() => {
    applyThemePreference(readStoredThemePreference());
  }, []);
  return <InlineScript html={THEME_INIT_SCRIPT} />;
}
