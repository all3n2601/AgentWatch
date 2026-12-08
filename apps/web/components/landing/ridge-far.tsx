// Distant ridge layer: two overlapping mountain silhouettes that dissolve into
// mist at the crest, with a scattering of far-town windows on the lower slope.

const MIST = "var(--lv-mist)";
const HILL_FAR = "var(--lv-hill-far)";
const GREEN = "var(--lv-glow-green)";
const SAMPLE_STEP_X = 12;

type Wave = { amp: number; period: number; phase: number };

function ridgeY(x: number, base: number, waves: Wave[]): number {
  return waves.reduce(
    (y, w) => y - w.amp * Math.sin(x / w.period + w.phase),
    base,
  );
}

function ridgeLine(base: number, waves: Wave[]): string {
  const points: string[] = [];
  for (let x = -40; x <= 2440; x += SAMPLE_STEP_X) {
    points.push(`${x} ${ridgeY(x, base, waves).toFixed(1)}`);
  }
  return `M ${points.join(" L ")}`;
}

const BACK_WAVES: Wave[] = [
  { amp: 62, period: 300, phase: 0.6 },
  { amp: 34, period: 131, phase: 1.9 },
  { amp: 13, period: 47, phase: 0.3 },
  { amp: 5, period: 17, phase: 2.2 },
];
const FRONT_WAVES: Wave[] = [
  { amp: 40, period: 380, phase: 2.4 },
  { amp: 22, period: 157, phase: 0.2 },
  { amp: 9, period: 59, phase: 1.1 },
  { amp: 3.5, period: 19, phase: 0.7 },
];
const BACK_BASE_Y = 380;
const FRONT_BASE_Y = 468;
const BACK_CREST = ridgeLine(BACK_BASE_Y, BACK_WAVES);
const FRONT_CREST = ridgeLine(FRONT_BASE_Y, FRONT_WAVES);

// Far-town windows: tiny, dim, clustered in three settlements on the front slope.
const TOWNS = [
  { cx: 560, count: 10, spread: 60 },
  { cx: 1880, count: 16, spread: 80 },
  { cx: 2160, count: 8, spread: 45 },
];
const TOWN_LIGHTS = TOWNS.flatMap((town, t) =>
  Array.from({ length: town.count }, (_, i) => {
    const jitter = Math.sin(i * 12.9898 + t * 78.233) * 43758.5453;
    const frac = jitter - Math.floor(jitter);
    const x = town.cx + (frac - 0.5) * 2 * town.spread;
    const crest = ridgeY(x, FRONT_BASE_Y, FRONT_WAVES);
    const y = crest + 10 + ((i * 7) % 5) * 6;
    return {
      key: `${t}-${i}`,
      x: Math.round(x),
      y: Math.round(y),
      opacity: 0.28 + ((i * 5) % 4) * 0.09,
    };
  }),
);

export function RidgeFar() {
  return (
    <svg
      className="lv-ridge-far"
      viewBox="0 0 2400 900"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient
          id="ridgefar-back"
          x1="0"
          y1="250"
          x2="0"
          y2="560"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor={MIST} stopOpacity={0.05} />
          <stop offset="0.45" stopColor={HILL_FAR} stopOpacity={0.55} />
          <stop offset="1" stopColor={HILL_FAR} stopOpacity={0.9} />
        </linearGradient>
        <linearGradient
          id="ridgefar-front"
          x1="0"
          y1="380"
          x2="0"
          y2="760"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor={HILL_FAR} />
          <stop offset="1" stopColor="var(--lv-hill-near)" />
        </linearGradient>
        <linearGradient id="ridgefar-mist" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={MIST} stopOpacity={0} />
          <stop offset="0.55" stopColor={MIST} stopOpacity={0.07} />
          <stop offset="1" stopColor={MIST} stopOpacity={0} />
        </linearGradient>
      </defs>

      <path
        d={`${BACK_CREST} L 2440 900 L -40 900 Z`}
        fill="url(#ridgefar-back)"
      />
      <path
        d={BACK_CREST}
        fill="none"
        stroke={MIST}
        strokeOpacity={0.07}
        strokeWidth={1}
      />
      <rect
        x={-40}
        y={400}
        width={2480}
        height={130}
        fill="url(#ridgefar-mist)"
      />
      <path
        d={`${FRONT_CREST} L 2440 900 L -40 900 Z`}
        fill="url(#ridgefar-front)"
      />
      <path
        d={FRONT_CREST}
        fill="none"
        stroke={MIST}
        strokeOpacity={0.1}
        strokeWidth={1}
      />

      <g className="lv-town" fill={GREEN}>
        {TOWN_LIGHTS.map((l) => (
          <rect
            key={l.key}
            x={l.x}
            y={l.y}
            width={2.5}
            height={2}
            opacity={l.opacity}
          />
        ))}
      </g>
    </svg>
  );
}

export default RidgeFar;
