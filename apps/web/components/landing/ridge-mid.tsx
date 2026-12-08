// Middle-distance layer: two bands of rolling hills, a sparse tree line along
// the upper crest, and a thin road catching moonlight on the nearer slope.

const MIST = "var(--lv-mist)";
const HILL_MID = "var(--lv-hill-mid)";
const HILL_FAR = "var(--lv-hill-far)";
const HILL_NEAR = "var(--lv-hill-near)";
const SAMPLE_STEP_X = 16;

type Wave = { amp: number; period: number; phase: number };

function hillY(x: number, base: number, waves: Wave[]): number {
  return waves.reduce(
    (y, w) => y - w.amp * Math.sin(x / w.period + w.phase),
    base,
  );
}

function hillLine(
  base: number,
  waves: Wave[],
  offsetY = 0,
  from = -40,
  to = 2440,
): string {
  const points: string[] = [];
  for (let x = from; x <= to; x += SAMPLE_STEP_X) {
    points.push(`${x} ${(hillY(x, base, waves) + offsetY).toFixed(1)}`);
  }
  return `M ${points.join(" L ")}`;
}

const UPPER_BASE_Y = 540;
const UPPER_WAVES: Wave[] = [
  { amp: 26, period: 270, phase: 1.2 },
  { amp: 14, period: 113, phase: 0.4 },
  { amp: 3, period: 37, phase: 2.0 },
];
const LOWER_BASE_Y = 566;
const LOWER_WAVES: Wave[] = [
  { amp: 20, period: 350, phase: 2.6 },
  { amp: 9, period: 141, phase: 1.5 },
];
const UPPER_CREST = hillLine(UPPER_BASE_Y, UPPER_WAVES);
const LOWER_CREST = hillLine(LOWER_BASE_Y, LOWER_WAVES);
// The road follows the lower band a little below its crest.
const ROAD = hillLine(LOWER_BASE_Y, LOWER_WAVES, 13, 1420, 2440);

// Sparse groves: [start x, count, spacing]. Conifers alternate with round crowns.
const GROVES: Array<[number, number, number]> = [
  [120, 6, 13],
  [470, 3, 15],
  [760, 5, 12],
  [1180, 4, 14],
  [1640, 7, 11],
  [1990, 3, 16],
  [2210, 5, 13],
];
const TREES = GROVES.flatMap(([start, count, spacing], g) =>
  Array.from({ length: count }, (_, i) => {
    const x = start + i * spacing + ((i * 7 + g * 3) % 5);
    const h = 12 + ((i * 11 + g * 5) % 4) * 4;
    return {
      key: `${g}-${i}`,
      x,
      h,
      round: (i + g) % 3 === 1,
      base: hillY(x, UPPER_BASE_Y, UPPER_WAVES) + 2,
    };
  }),
);

export function RidgeMid() {
  return (
    <svg
      className="lv-ridge-mid"
      viewBox="0 0 2400 900"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient
          id="ridgemid-upper"
          x1="0"
          y1="480"
          x2="0"
          y2="720"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor={HILL_MID} stopOpacity={0.8} />
          <stop offset="1" stopColor={HILL_FAR} />
        </linearGradient>
        <linearGradient
          id="ridgemid-lower"
          x1="0"
          y1="540"
          x2="0"
          y2="760"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor={HILL_FAR} />
          <stop offset="1" stopColor={HILL_NEAR} />
        </linearGradient>
        <linearGradient
          id="ridgemid-glint"
          x1="1420"
          y1="0"
          x2="2440"
          y2="0"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor={MIST} stopOpacity={0} />
          <stop offset="0.38" stopColor={MIST} stopOpacity={0.12} />
          <stop offset="0.5" stopColor={MIST} stopOpacity={0.5} />
          <stop offset="0.62" stopColor={MIST} stopOpacity={0.12} />
          <stop offset="1" stopColor={MIST} stopOpacity={0} />
        </linearGradient>
      </defs>

      <path
        d={`${UPPER_CREST} L 2440 900 L -40 900 Z`}
        fill="url(#ridgemid-upper)"
      />
      <path
        d={UPPER_CREST}
        fill="none"
        stroke={MIST}
        strokeOpacity={0.08}
        strokeWidth={1}
      />
      <g fill={HILL_NEAR}>
        {TREES.map((t) =>
          t.round ? (
            <ellipse
              key={t.key}
              cx={t.x}
              cy={t.base - t.h * 0.42}
              rx={t.h * 0.34}
              ry={t.h * 0.46}
            />
          ) : (
            <path
              key={t.key}
              d={`M ${t.x} ${t.base - t.h} L ${t.x + t.h * 0.26} ${t.base} L ${t.x - t.h * 0.26} ${t.base} Z`}
            />
          ),
        )}
      </g>
      <path
        d={`${LOWER_CREST} L 2440 900 L -40 900 Z`}
        fill="url(#ridgemid-lower)"
      />
      <path
        d={LOWER_CREST}
        fill="none"
        stroke={MIST}
        strokeOpacity={0.06}
        strokeWidth={1}
      />
      <path
        d={ROAD}
        fill="none"
        stroke={MIST}
        strokeOpacity={0.07}
        strokeWidth={1.5}
      />
      <path
        d={ROAD}
        fill="none"
        stroke="url(#ridgemid-glint)"
        strokeWidth={1.2}
      />
    </svg>
  );
}

export default RidgeMid;
