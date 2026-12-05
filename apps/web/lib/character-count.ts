/**
 * The number of Unicode code points in `value`, which is how the worker's Python `len()` (and
 * its Pydantic length limits) count characters. JavaScript's `length` counts UTF-16 code units,
 * so an emoji or another character outside the Basic Multilingual Plane counts 2 there; a web
 * check against a worker limit must use this instead.
 */
export function characterCount(value: string): number {
  return [...value].length;
}
