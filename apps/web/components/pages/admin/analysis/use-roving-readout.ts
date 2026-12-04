"use client";

import * as React from "react";

/**
 * Keyboard and pointer access to the marks of a chart. The chart is one tab stop; the arrow
 * keys move between marks (Up and Down by a row of `columns`), Home and End jump to the ends,
 * and the focused or hovered mark's sentence is shown in a readout line that is announced
 * politely. Hover is never the only way to read a value.
 */
export function useRovingReadout(count: number, columns = count) {
  const [active, setActive] = React.useState(0);
  const [hovered, setHovered] = React.useState<number | null>(null);
  const [focused, setFocused] = React.useState(false);
  const refs = React.useRef<(HTMLElement | SVGElement | null)[]>([]);

  const move = (to: number) => {
    const next = Math.max(0, Math.min(count - 1, to));
    setActive(next);
    refs.current[next]?.focus();
  };

  const onKeyDown = (index: number) => (event: React.KeyboardEvent) => {
    const step: Record<string, number> = {
      ArrowRight: 1,
      ArrowLeft: -1,
      ArrowDown: columns,
      ArrowUp: -columns,
    };
    if (event.key in step) move(index + step[event.key]);
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(count - 1);
    else return;
    event.preventDefault();
  };

  const itemProps = (index: number) => ({
    ref: (node: HTMLElement | SVGElement | null) => {
      refs.current[index] = node;
    },
    tabIndex: index === Math.min(active, count - 1) ? 0 : -1,
    onFocus: () => {
      setActive(index);
      setFocused(true);
    },
    onBlur: () => setFocused(false),
    onMouseEnter: () => setHovered(index),
    onMouseLeave: () => setHovered(null),
    onKeyDown: onKeyDown(index),
  });

  /** The mark to describe: hovered first, else the focused one; null when neither. */
  const shown = hovered ?? (focused ? active : null);
  return { itemProps, shown, active };
}
