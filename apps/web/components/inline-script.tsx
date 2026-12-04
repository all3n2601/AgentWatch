"use client";

/**
 * An inline script that runs only from the server-rendered HTML, as the browser parses it.
 *
 * When React renders this element in the browser (a not-found or error page re-renders the
 * root layout there), a script element would never run, and React warns about it. So the
 * browser render marks it `text/plain`, a data block React accepts; the server HTML keeps
 * `text/javascript`, and `suppressHydrationWarning` covers that one attribute. This is the
 * pattern in Next's "Preventing flash before hydration" guide.
 */
export function InlineScript({ html }: { html: string }) {
  return (
    <script
      type={typeof window === "undefined" ? "text/javascript" : "text/plain"}
      suppressHydrationWarning
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
