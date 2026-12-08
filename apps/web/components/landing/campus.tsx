// Hero campus: the four stops a run travels through. The page lights each
// building via [data-building] / .lv-lights and animates the .lv-route paths,
// so route `d` strings stay in absolute viewBox units (no parent transforms).

import { Agents } from "./agents";
import { CAMPUS_ROUTES } from "./campus-routes";

const BODY = "var(--lv-body)";
const EDGE = "var(--lv-edge)";
const DEEP = "var(--lv-side)";
const GREEN = "var(--lv-glow-green)";
const AMBER = "var(--lv-glow-amber)";
// Side faces recede up and to the right by this offset (flat isometric cue).
const DEPTH_X = 16;
const DEPTH_Y = 8;

type Box = { x: number; y: number; w: number; h: number };
type Pane = { key: string; x: number; y: number; opacity: number };

// Deterministic "is this window lit" pattern so renders never change.
const PANE_OPACITIES = [0, 0.32, 0.88, 0, 0.6, 0.2, 0.75, 0, 0.45, 0.95, 0.28];
function paneOpacity(col: number, row: number, seed: number): number {
  return PANE_OPACITIES[
    (col * 7 + row * 5 + seed * 3 + col * row) % PANE_OPACITIES.length
  ];
}

function paneGrid(
  x0: number,
  y0: number,
  cols: number,
  rows: number,
  dx: number,
  dy: number,
  seed: number,
): Pane[] {
  const panes: Pane[] = [];
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      panes.push({
        key: `${seed}-${col}-${row}`,
        x: x0 + col * dx,
        y: y0 + row * dy,
        opacity: paneOpacity(col, row, seed),
      });
    }
  }
  return panes;
}

const isDoorway = (p: Pane) => p.y >= 530 && p.x > 1025 && p.x < 1070;
const MODEL_PANES = [
  ...paneGrid(888, 462, 14, 4, 24, 26, 1)
    .filter((p) => !isDoorway(p))
    .map((p) => ({ ...p, w: 12, h: 18 })),
  ...paneGrid(932, 402, 10, 2, 25, 24, 2).map((p) => ({ ...p, w: 12, h: 16 })),
  ...paneGrid(985, 358, 6, 1, 24, 0, 3).map((p) => ({ ...p, w: 10, h: 18 })),
];
const LIBRARY_WINDOWS = Array.from({ length: 8 }, (_, i) => ({
  x: 1313 + i * 32,
  warm: i === 3 || i === 4,
  opacity: [0.5, 0.7, 0.42, 0.8, 0.8, 0.6, 0.35, 0.66][i],
}));
const SHELF_YS = [528, 540, 552, 564, 576];
const BOOK_DASHES = [
  "2 1 3 1.5 1.5 1",
  "3 1 1.5 2 2 1",
  "1.5 1 2.5 1 3 2",
  "2.5 1.5 2 1 1 1.5",
  "3 2 1.5 1 2 1",
];
const CLERESTORY = paneGrid(1340, 467, 14, 1, 14, 0, 4);
const PIN_STEPS = [0, 1, 2, 3, 4, 5, 6];
const GATE_SLITS = [0, 1, 2, 3, 4, 5, 6];
const TRACE_YS = [506, 520, 534, 548, 562];
const TRACE_XS = [1674, 1686, 1698, 1710];
const DOME_MERIDIANS = [0.42, 0.78];
// Dome parallels at latitudes 20°, 42°, 65° for a 66 x 56 ellipse centred at (1050, 348).
const DOME_PARALLELS = [
  { y: 328.8, hw: 62 },
  { y: 310.5, hw: 49 },
  { y: 297.2, hw: 27.9 },
];
const LAMP_XS = [846, 1272, 1594, 1822, 1990];
const TREES = [
  { x: 660, h: 44 },
  { x: 675, h: 30 },
  { x: 1256, h: 40 },
  { x: 1796, h: 52 },
  { x: 1812, h: 36 },
  { x: 2050, h: 30 },
];

function Block({ x, y, w, h }: Box) {
  const topFace = `${x},${y} ${x + DEPTH_X},${y - DEPTH_Y} ${x + w + DEPTH_X},${y - DEPTH_Y} ${x + w},${y}`;
  const sideFace = `${x + w},${y} ${x + w + DEPTH_X},${y - DEPTH_Y} ${x + w + DEPTH_X},${y + h - DEPTH_Y} ${x + w},${y + h}`;
  return (
    <g>
      <polygon
        points={sideFace}
        fill="url(#campus-side)"
        stroke={EDGE}
        strokeOpacity={0.35}
        strokeWidth={1}
      />
      <polygon
        points={topFace}
        fill={EDGE}
        fillOpacity={0.45}
        stroke={EDGE}
        strokeWidth={1}
      />
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        fill="url(#campus-body)"
        stroke={EDGE}
        strokeOpacity={0.6}
        strokeWidth={1}
      />
    </g>
  );
}

function Spill({ cx, rx }: { cx: number; rx: number }) {
  return <ellipse cx={cx} cy={606} rx={rx} ry={14} fill="url(#campus-spill)" />;
}

function Tree({ x, h }: { x: number; h: number }) {
  const w = h * 0.24;
  return (
    <path
      d={`M ${x} ${602 - h} C ${x + w} ${602 - h * 0.62}, ${x + w} ${602}, ${x} ${602} C ${x - w} ${602}, ${x - w} ${602 - h * 0.62}, ${x} ${602 - h} Z`}
      fill="var(--lv-hill-near)"
      stroke={EDGE}
      strokeOpacity={0.3}
      strokeWidth={1}
    />
  );
}

export function Campus() {
  return (
    <svg
      className="lv-campus"
      viewBox="0 0 2400 900"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id="campus-body" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={BODY} />
          <stop offset="1" stopColor="var(--lv-hill-near)" />
        </linearGradient>
        <linearGradient id="campus-side" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={DEEP} />
          <stop offset="1" stopColor="var(--lv-side-deep)" />
        </linearGradient>
        <linearGradient
          id="campus-lawn"
          x1="0"
          y1="600"
          x2="0"
          y2="700"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor="var(--lv-hill-near)" />
          <stop offset="1" stopColor={DEEP} />
        </linearGradient>
        <linearGradient id="campus-portal" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={GREEN} stopOpacity={0.05} />
          <stop offset="1" stopColor={GREEN} stopOpacity={0.4} />
        </linearGradient>
        <linearGradient id="campus-dome" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={GREEN} stopOpacity={0.12} />
          <stop offset="1" stopColor={GREEN} stopOpacity={0.42} />
        </linearGradient>
        <radialGradient id="campus-beacon">
          <stop offset="0" stopColor={AMBER} stopOpacity={0.6} />
          <stop offset="1" stopColor={AMBER} stopOpacity={0} />
        </radialGradient>
        <radialGradient id="campus-halo">
          <stop offset="0" stopColor={GREEN} stopOpacity={0.4} />
          <stop offset="1" stopColor={GREEN} stopOpacity={0} />
        </radialGradient>
        <radialGradient id="campus-spill">
          <stop offset="0" stopColor={GREEN} stopOpacity={0.16} />
          <stop offset="1" stopColor={GREEN} stopOpacity={0} />
        </radialGradient>
        <filter id="campus-bloom" x="-20%" y="-40%" width="140%" height="180%">
          <feGaussianBlur stdDeviation="3.5" />
        </filter>
      </defs>

      {/* Lawn and stepped plinth; the front edge sits under the foreground layer. */}
      <path
        d="M -40 640 C 300 636, 500 628, 600 622 C 700 610, 760 601, 820 600 L 1820 600 C 1900 601, 2100 610, 2440 622 V 900 H -40 Z"
        fill="url(#campus-lawn)"
      />
      <path
        d="M -40 640 C 300 636, 500 628, 600 622 C 700 610, 760 601, 820 600 L 1820 600 C 1900 601, 2100 610, 2440 622"
        fill="none"
        stroke={EDGE}
        strokeOpacity={0.45}
        strokeWidth={1}
      />
      <Block x={860} y={572} w={390} h={28} />
      <rect x={1030} y={572} width={40} height={28} fill={DEEP} />
      {[579, 586, 593].map((y) => (
        <line
          key={y}
          x1={1030}
          y1={y}
          x2={1070}
          y2={y}
          stroke={EDGE}
          strokeOpacity={0.6}
          strokeWidth={1}
        />
      ))}

      {/* Walkways under the animated routes. */}
      {CAMPUS_ROUTES.map((r) => (
        <path
          key={`walk-${r.id}`}
          d={r.d}
          fill="none"
          stroke={BODY}
          strokeWidth={9}
          strokeLinecap="round"
        />
      ))}
      {TREES.map((t) => (
        <Tree key={t.x} x={t.x} h={t.h} />
      ))}

      <g id="b-gateway" data-building="gateway">
        <path d="M 722 600 V 492 A 25 25 0 0 1 772 492 V 600 Z" fill={DEEP} />
        <polygon
          points="804,404 820,396 820,592 804,600"
          fill="url(#campus-side)"
          stroke={EDGE}
          strokeOpacity={0.35}
          strokeWidth={1}
        />
        <polygon
          points="722,404 738,396 738,432 722,440"
          fill="url(#campus-side)"
        />
        <g fill={EDGE} fillOpacity={0.45} stroke={EDGE} strokeWidth={1}>
          <polygon points="690,404 706,396 738,396 722,404" />
          <polygon points="772,404 788,396 820,396 804,404" />
          <polygon points="722,440 738,432 788,432 772,440" />
        </g>
        <path
          d="M 690 600 V 404 H 722 V 440 H 772 V 404 H 804 V 600 H 772 V 492 A 25 25 0 0 0 722 492 V 600 Z"
          fill="url(#campus-body)"
          stroke={EDGE}
          strokeOpacity={0.6}
          strokeWidth={1}
        />
        <line
          x1={722}
          y1={462}
          x2={772}
          y2={462}
          stroke={EDGE}
          strokeOpacity={0.5}
          strokeWidth={1}
        />
        <rect
          x={745}
          y={384}
          width={4}
          height={50}
          fill={BODY}
          stroke={EDGE}
          strokeOpacity={0.6}
          strokeWidth={1}
        />
        <rect x={739} y={382} width={16} height={4} fill={EDGE} />
        <g className="lv-lights">
          <Spill cx={747} rx={70} />
          <path
            d="M 722 600 V 492 A 25 25 0 0 1 772 492 V 600 Z"
            fill="url(#campus-portal)"
          />
          <circle cx={747} cy={376} r={44} fill="url(#campus-beacon)" />
          <circle cx={747} cy={376} r={4} fill={AMBER} />
          {[0, 1, 2, 3, 4, 5].map((k) => (
            <rect
              key={`lintel-${k}`}
              x={728 + k * 8}
              y={449}
              width={3}
              height={3}
              fill={GREEN}
              opacity={k % 3 === 1 ? 0.35 : 0.85}
            />
          ))}
          {GATE_SLITS.flatMap((k) =>
            [703, 785].map((x) => (
              <rect
                key={`slit-${x}-${k}`}
                x={x}
                y={418 + k * 24}
                width={6}
                height={14}
                rx={1}
                fill={GREEN}
                opacity={paneOpacity(k, x, 5) || 0.18}
              />
            )),
          )}
        </g>
      </g>

      <g id="b-model" data-building="model">
        <Block x={880} y={450} w={340} h={122} />
        <Block x={920} y={392} w={260} h={58} />
        <Block x={970} y={348} w={160} h={44} />
        <path d="M 984 348 A 66 56 0 0 1 1116 348 Z" fill="url(#campus-body)" />
        <rect
          x={1048}
          y={268}
          width={4}
          height={26}
          fill={BODY}
          stroke={EDGE}
          strokeOpacity={0.6}
          strokeWidth={1}
        />
        {MODEL_PANES.filter((p) => p.opacity === 0).map((p) => (
          <rect
            key={p.key}
            x={p.x}
            y={p.y}
            width={p.w}
            height={p.h}
            fill={DEEP}
            stroke={EDGE}
            strokeOpacity={0.35}
            strokeWidth={1}
          />
        ))}
        <rect x={1034} y={536} width={32} height={36} fill={DEEP} />
        <g className="lv-lights">
          <Spill cx={1050} rx={190} />
          <g id="campus-model-panes">
            {MODEL_PANES.filter((p) => p.opacity > 0).map((p) => (
              <rect
                key={p.key}
                x={p.x}
                y={p.y}
                width={p.w}
                height={p.h}
                fill={GREEN}
                opacity={p.opacity}
              />
            ))}
          </g>
          <use
            href="#campus-model-panes"
            filter="url(#campus-bloom)"
            opacity={0.6}
          />
          <path
            d="M 1034 572 V 548 A 16 12 0 0 1 1066 548 V 572 Z"
            fill="url(#campus-portal)"
          />
          <path
            d="M 984 348 A 66 56 0 0 1 1116 348 Z"
            fill="url(#campus-dome)"
          />
          <circle cx={1050} cy={266} r={2.5} fill={GREEN} />
        </g>
        <g fill="none" stroke={BODY} strokeWidth={2.2}>
          {DOME_MERIDIANS.flatMap((s) => [
            <path
              key={`m+${s}`}
              d={`M ${1050 + 66 * s} 348 A ${66 * s} 56 0 0 0 1050 292`}
            />,
            <path
              key={`m-${s}`}
              d={`M ${1050 - 66 * s} 348 A ${66 * s} 56 0 0 1 1050 292`}
            />,
          ])}
          <line x1={1050} y1={292} x2={1050} y2={348} />
          {DOME_PARALLELS.map((p) => (
            <line
              key={p.y}
              x1={1050 - p.hw}
              y1={p.y}
              x2={1050 + p.hw}
              y2={p.y}
            />
          ))}
        </g>
        <path
          d="M 984 348 A 66 56 0 0 1 1116 348"
          fill="none"
          stroke={EDGE}
          strokeWidth={1.2}
        />
        <line
          x1={978}
          y1={348}
          x2={1122}
          y2={348}
          stroke={EDGE}
          strokeWidth={2}
        />
      </g>

      <g id="b-retrieval" data-building="retrieval">
        <Block x={1300} y={490} w={270} h={110} />
        <Block x={1292} y={480} w={286} h={10} />
        <Block x={1330} y={462} w={210} h={18} />
        {CLERESTORY.filter((p) => p.opacity === 0).map((p) => (
          <rect key={p.key} x={p.x} y={p.y} width={8} height={6} fill={DEEP} />
        ))}
        <g className="lv-lights">
          <Spill cx={1435} rx={150} />
          {LIBRARY_WINDOWS.map((w) => (
            <path
              key={`glass-${w.x}`}
              d={`M ${w.x} 584 V 516 A 10 10 0 0 1 ${w.x + 20} 516 V 584 Z`}
              fill={w.warm ? AMBER : GREEN}
              opacity={w.warm ? 0.78 : w.opacity}
            />
          ))}
          {CLERESTORY.filter((p) => p.opacity > 0).map((p) => (
            <rect
              key={p.key}
              x={p.x}
              y={p.y}
              width={8}
              height={6}
              fill={GREEN}
              opacity={p.opacity * 0.8}
            />
          ))}
          <path
            d="M 1430 600 V 579 A 5 5 0 0 1 1440 579 V 600 Z"
            fill={GREEN}
            opacity={0.6}
          />
        </g>
        {LIBRARY_WINDOWS.map((w) => (
          <g key={`stack-${w.x}`}>
            {SHELF_YS.map((y, row) => (
              <line
                key={`b-${y}`}
                x1={w.x + 2}
                y1={y - 4.5}
                x2={w.x + 18}
                y2={y - 4.5}
                stroke={DEEP}
                strokeOpacity={0.85}
                strokeWidth={8}
                strokeDasharray={BOOK_DASHES[(row + w.x) % BOOK_DASHES.length]}
              />
            ))}
            {SHELF_YS.map((y) => (
              <line
                key={`s-${y}`}
                x1={w.x}
                y1={y}
                x2={w.x + 20}
                y2={y}
                stroke={BODY}
                strokeWidth={1.5}
              />
            ))}
            <path
              d={`M ${w.x} 584 V 516 A 10 10 0 0 1 ${w.x + 20} 516 V 584 Z`}
              fill="none"
              stroke={EDGE}
              strokeWidth={1.2}
            />
          </g>
        ))}
      </g>

      <g id="b-cpu" data-building="cpu">
        <rect
          x={1650}
          y={592}
          width={84}
          height={8}
          fill={DEEP}
          stroke={EDGE}
          strokeOpacity={0.4}
          strokeWidth={1}
        />
        {PIN_STEPS.map((k) => (
          <g key={`pin-${k}`} fill={BODY} stroke={EDGE} strokeWidth={1}>
            <rect x={1626} y={492 + k * 14} width={10} height={5} />
            <rect x={1764} y={484 + k * 14} width={10} height={5} />
            <rect x={1656 + k * 14} y={462} width={5} height={10} />
          </g>
        ))}
        <Block x={1636} y={480} w={112} h={112} />
        <g stroke={EDGE} strokeOpacity={0.75} strokeWidth={1.2}>
          {TRACE_YS.map((y) => (
            <line key={`th-${y}`} x1={1636} y1={y + 3} x2={1748} y2={y + 3} />
          ))}
          {TRACE_XS.map((x) => (
            <line key={`tv-${x}`} x1={x} y1={480} x2={x} y2={592} />
          ))}
        </g>
        <rect
          x={1660}
          y={504}
          width={64}
          height={64}
          rx={3}
          fill={DEEP}
          stroke={EDGE}
          strokeWidth={1.2}
        />
        <g className="lv-lights">
          <Spill cx={1692} rx={90} />
          <circle cx={1692} cy={536} r={62} fill="url(#campus-halo)" />
          <rect
            x={1674}
            y={518}
            width={36}
            height={36}
            rx={2}
            fill={GREEN}
            opacity={0.9}
          />
          {TRACE_YS.map((y) => (
            <circle
              key={`via-${y}`}
              cx={1641}
              cy={y + 3}
              r={1.6}
              fill={GREEN}
              opacity={0.7}
            />
          ))}
          {TRACE_XS.map((x) => (
            <circle
              key={`via-${x}`}
              cx={x}
              cy={486}
              r={1.6}
              fill={GREEN}
              opacity={0.7}
            />
          ))}
        </g>
        <g stroke={BODY} strokeWidth={1.2} opacity={0.8}>
          <line x1={1686} y1={518} x2={1686} y2={554} />
          <line x1={1698} y1={518} x2={1698} y2={554} />
          <line x1={1674} y1={530} x2={1710} y2={530} />
          <line x1={1674} y1={542} x2={1710} y2={542} />
        </g>
      </g>

      <g className="lv-lamps">
        {LAMP_XS.map((x) => (
          <g key={`lamp-${x}`}>
            <line
              x1={x}
              y1={603}
              x2={x}
              y2={576}
              stroke={EDGE}
              strokeWidth={1.5}
            />
            <circle cx={x} cy={575} r={13} fill="url(#campus-halo)" />
            <rect
              x={x - 3}
              y={572}
              width={6}
              height={3}
              rx={1}
              fill={GREEN}
              opacity={0.9}
            />
          </g>
        ))}
      </g>

      {CAMPUS_ROUTES.map((r) => (
        <path
          key={r.id}
          id={r.id}
          className="lv-route"
          d={r.d}
          fill="none"
          stroke={GREEN}
          strokeOpacity={0.25}
          strokeWidth={3}
          strokeDasharray="2 10"
          strokeLinecap="round"
        />
      ))}

      <Agents />

      {/* One run passing through the four stations, then starting over. SMIL, so the page's
          reduced-motion rule hides it (landing.css: `.lv-packet`). */}
      {CAMPUS_ROUTES.map((r, index) => {
        const start = index * 0.22 + 0.04;
        const end = start + 0.2;
        const times = `0;${start};${end};1`;
        return (
          <circle
            key={`packet-${r.id}`}
            className="lv-packet"
            r={7}
            fill={GREEN}
            opacity={0}
          >
            <animateMotion
              dur="10s"
              begin="2.6s"
              repeatCount="indefinite"
              calcMode="linear"
              keyPoints="0;0;1;1"
              keyTimes={times}
            >
              <mpath href={`#${r.id}`} />
            </animateMotion>
            <animate
              attributeName="opacity"
              dur="10s"
              begin="2.6s"
              repeatCount="indefinite"
              values="0;0;1;1;0;0"
              keyTimes={`0;${start};${start + 0.02};${end - 0.02};${end};1`}
            />
          </circle>
        );
      })}
    </svg>
  );
}

export default Campus;
