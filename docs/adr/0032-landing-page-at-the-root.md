# 0032: Serve a landing page at the root address to visitors without a session

Date: December 8, 2026. Status: proposed in the `feature/landing-page` PR. Not yet deployed.

Until now a visitor with no session who opened the web app's address was redirected to `/login`.
The owner wants the first thing a new visitor sees to be a landing page that explains the product,
with sign-in one click away.

**Decision.**

- **The proxy rewrites, it does not redirect.** In `required` mode, `decideProxy` returns a
  `rewrite` to `/welcome` for a request to exactly `/` that has no session cookie.
  The address bar keeps `/`, so the same address is the landing page for a visitor and the Home for
  a signed-in member. A signed-in visitor, and any mode other than `required` (local development
  with sign-in off), get the app at `/` as before. `/welcome` is also a public path.
- **Static page, no worker call.** The page shows no recorded data and reads nothing from the worker;
  the one chart is labelled as an illustration. Accounts stay invite-only, so every call to action is
  "Sign in" and there is no sign-up form.
- **Motion is CSS scroll-driven animation, no library.** The parallax, the filling bar and the
  pinned run-through use `animation-timeline` (`scroll()` and `view()`), so the page adds no
  dependency and no client script except a small pointer-follow effect. The still page (layers in
  place, lights on, all four stages written out) is the base style; motion is added only under
  `@supports (animation-timeline: view())` and `prefers-reduced-motion: no-preference`, so Firefox
  today and visitors who ask for less motion get the complete still page. The pointer effect is off
  for touch screens and reduced motion. The small agents on the campus (a queue at the gateway door,
  others walking the paths with a step, two at work) are SVG; the walkers use SMIL `animateMotion`
  so they follow the same paths as the packets, and reduced motion hides the walkers and leaves the
  standing agents still.
- **The web deploy check changes with it.** `GET /` used to be the check that the app is guarded
  (307 to `/login`); it now answers 200 with the landing page in `required` mode.
  [`deploy/web-deploy/probe.py`](../../deploy/web-deploy/probe.py) now expects `GET /` to answer 200
  with the `data-landing` marker, and uses `GET /runs`, a page behind sign-in, for the 307 guard
  check. A 200 at `/` without the marker still fails, so a service running with sign-in off is not
  mistaken for a healthy one. With `AGENTWATCH_WEB_AUTH=off` the driver expects 200 at `/` and skips
  the guard check, as before.

**Consequences.** Tests that expected `/` to redirect now use `/runs` for the guard, and a new
landing spec covers the rewrite, the signed-in root and the reduced-motion page.
The page was checked in Chromium only; Safari and Firefox were not opened.
Search engines may now index `/`; the landing page carries no private data.
