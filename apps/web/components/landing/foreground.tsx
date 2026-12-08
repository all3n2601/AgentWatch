// Near foreground: a dark pine ridge that frames the campus, two cable pylons
// carrying a swag of wire across the top, and server racks with status LEDs.
// Everything from y = 640 down is solid so it hides the campus plinth edge.

const SILHOUETTE = "var(--lv-silhouette)";
const EDGE = "var(--lv-edge)";
const MIST = "var(--lv-mist)";
const GREEN = "var(--lv-glow-green)";
const COVER_TOP_Y = 640;

// Ground edge: rises toward both sides, stays at or above COVER_TOP_Y in the middle.
const GROUND =
  "M -40 430 C 150 440, 330 500, 470 560 C 560 598, 620 622, 720 634 C 900 642, 1060 630, 1200 634 C 1340 638, 1500 642, 1700 634 C 1800 628, 1860 606, 1950 570 C 2090 510, 2260 445, 2440 430 V 900 H -40 Z";

function pinePath(x: number, base: number, h: number): string {
  const tiers = 7;
  const halfWidth = h * 0.21;
  const right: string[] = [];
  const left: string[] = [];
  for (let i = 1; i <= tiers; i += 1) {
    const t = i / tiers;
    const y = base - h + h * t * 0.92;
    const out = halfWidth * Math.pow(t, 0.85);
    right.push(
      `L ${(x + out).toFixed(1)} ${y.toFixed(1)}`,
      `L ${(x + out * 0.42).toFixed(1)} ${(y - h * 0.035).toFixed(1)}`,
    );
    left.unshift(
      `L ${(x - out * 0.42).toFixed(1)} ${(y - h * 0.035).toFixed(1)}`,
      `L ${(x - out).toFixed(1)} ${y.toFixed(1)}`,
    );
  }
  right.pop();
  left.shift();
  return `M ${x} ${base - h} ${right.join(" ")} L ${x + 3} ${base} L ${x - 3} ${base} ${left.join(" ")} Z`;
}

// [x, base y, height]. Tall stands frame both edges; the middle stays clear
// so the campus doors and routes remain visible.
const PINES: Array<[number, number, number]> = [
  [-20, 450, 430],
  [40, 455, 350],
  [95, 470, 390],
  [150, 485, 300],
  [205, 500, 330],
  [262, 520, 250],
  [318, 535, 270],
  [372, 550, 200],
  [428, 565, 175],
  [478, 580, 130],
  [530, 598, 96],
  [580, 616, 58],
  [1872, 612, 60],
  [1922, 596, 92],
  [1972, 580, 136],
  [2025, 562, 170],
  [2080, 548, 220],
  [2132, 530, 205],
  [2185, 512, 280],
  [2240, 495, 255],
  [2295, 478, 330],
  [2350, 465, 300],
  [2405, 452, 400],
  [2450, 450, 350],
];

const PYLONS = [
  { x: 440, base: 600, top: 118 },
  { x: 1960, base: 600, top: 134 },
];
const BRACE_STEPS = [0, 1, 2, 3, 4, 5];

function Pylon({ x, base, top }: { x: number; base: number; top: number }) {
  const legAt = (t: number) => 46 - 36 * t;
  const braces = BRACE_STEPS.map((k) => {
    const t0 = k / BRACE_STEPS.length;
    const t1 = (k + 1) / BRACE_STEPS.length;
    const y0 = base - (base - top) * t0;
    const y1 = base - (base - top) * t1;
    return `M ${x - legAt(t0)} ${y0} L ${x + legAt(t1)} ${y1} M ${x + legAt(t0)} ${y0} L ${x - legAt(t1)} ${y1} M ${x - legAt(t1)} ${y1} H ${x + legAt(t1)}`;
  }).join(" ");
  return (
    <g fill="none" stroke={SILHOUETTE} strokeLinecap="square">
      <path
        d={`M ${x - 46} ${base} L ${x - 10} ${top} M ${x + 46} ${base} L ${x + 10} ${top}`}
        strokeWidth={4}
      />
      <path d={braces} strokeWidth={1.6} />
      <path
        d={`M ${x - 64} ${top + 26} H ${x + 64} M ${x - 44} ${top + 58} H ${x + 44} M ${x - 10} ${top} L ${x} ${top - 16} L ${x + 10} ${top}`}
        strokeWidth={3}
      />
      <path
        d={`M ${x - 46} ${base} L ${x - 10} ${top} L ${x} ${top - 16} L ${x + 10} ${top} L ${x + 46} ${base}`}
        stroke={EDGE}
        strokeOpacity={0.22}
        strokeWidth={1}
      />
    </g>
  );
}

const RACKS = [
  { x: 610, y: 566, w: 44, h: 80, units: 6 },
  { x: 658, y: 594, w: 32, h: 52, units: 4 },
  { x: 1846, y: 576, w: 42, h: 70, units: 6 },
];

export function Foreground() {
  const [left, right] = PYLONS;
  const swag = `M ${left.x + 64} ${left.top + 26} C ${left.x + 500} ${left.top + 116}, ${right.x - 500} ${right.top + 116}, ${right.x - 64} ${right.top + 26}`;
  return (
    <svg
      className="lv-fore"
      viewBox="0 0 2400 900"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient
          id="fore-cable"
          x1="0"
          y1="0"
          x2="2400"
          y2="0"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor={MIST} stopOpacity={0.1} />
          <stop offset="0.5" stopColor={MIST} stopOpacity={0.22} />
          <stop offset="1" stopColor={MIST} stopOpacity={0.1} />
        </linearGradient>
      </defs>

      <g fill="none" stroke="url(#fore-cable)" strokeWidth={1}>
        <path d={swag} />
        <path
          d={`M -40 ${left.top + 96} Q ${left.x - 260} ${left.top + 110}, ${left.x - 64} ${left.top + 26}`}
        />
        <path
          d={`M -40 ${left.top + 120} Q ${left.x - 240} ${left.top + 128}, ${left.x - 44} ${left.top + 58}`}
        />
        <path
          d={`M ${right.x + 64} ${right.top + 26} Q ${right.x + 260} ${right.top + 110}, 2440 ${right.top + 96}`}
        />
        <path
          d={`M ${right.x + 44} ${right.top + 58} Q ${right.x + 240} ${right.top + 128}, 2440 ${right.top + 120}`}
        />
      </g>
      {PYLONS.map((p) => (
        <Pylon key={p.x} {...p} />
      ))}

      <path d={GROUND} fill={SILHOUETTE} />
      <rect
        x={-40}
        y={COVER_TOP_Y}
        width={2480}
        height={900 - COVER_TOP_Y}
        fill={SILHOUETTE}
      />
      <g fill={SILHOUETTE}>
        {PINES.map(([x, base, h]) => (
          <path key={x} d={pinePath(x, base, h)} />
        ))}
      </g>

      {RACKS.map((r) => (
        <g key={r.x}>
          <rect
            x={r.x}
            y={r.y}
            width={r.w}
            height={r.h}
            fill={SILHOUETTE}
            stroke={EDGE}
            strokeOpacity={0.3}
            strokeWidth={1}
          />
          {Array.from({ length: r.units }, (_, u) => (
            <line
              key={u}
              x1={r.x + 5}
              y1={r.y + 10 + u * 11}
              x2={r.x + r.w - 5}
              y2={r.y + 10 + u * 11}
              stroke={EDGE}
              strokeOpacity={0.14}
              strokeWidth={1}
            />
          ))}
        </g>
      ))}
      <path
        d="M 690 624 C 720 646, 760 640, 820 644"
        fill="none"
        stroke={EDGE}
        strokeOpacity={0.18}
        strokeWidth={1.2}
      />

      <g className="lv-leds" fill={GREEN}>
        {RACKS.flatMap((r) =>
          Array.from({ length: r.units }, (_, u) => (
            <rect
              key={`${r.x}-${u}`}
              x={r.x + r.w - 9 - (u % 2) * 5}
              y={r.y + 5 + u * 11}
              width={2}
              height={2}
              opacity={[0.9, 0.35, 0.7, 0.55][(u + r.units) % 4]}
            />
          )),
        )}
        {PYLONS.map((p) => (
          <circle key={p.x} cx={p.x} cy={p.top - 18} r={1.8} opacity={0.75} />
        ))}
      </g>
    </svg>
  );
}

export default Foreground;
