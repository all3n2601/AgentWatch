/**
 * Marks a platform-admin screen. The stylesheet (app/globals.css) shrinks the spacing, type scale
 * and radii of any screen that contains this marker, shell included. It is hidden and holds no
 * content, so it changes nothing else. Pages under `/admin` get it from their layout; admin pages
 * that live elsewhere (Data quality, Controls) render it themselves.
 */
export function AdminPageMarker() {
  return <span data-admin-page hidden />;
}
