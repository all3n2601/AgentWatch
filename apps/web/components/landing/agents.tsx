import { CAMPUS_ROUTES } from "./campus-routes";

// Little agents on the campus: a queue waiting at the gateway, others carrying a step along each
// path and going in at the next building's door, and a couple at work. Pure decoration in the
// campus's own 2400 x 900 space (aria-hidden by the svg). The walkers are SMIL, so the page hides
// them under reduced motion (landing.css: `.lv-walker`); the standing agents stay.

type Parcel = "wait" | "work" | null;

/** One agent with its feet at (0, 0), about 44 units tall, facing right. */
function Agent({ parcel = null }: { parcel?: Parcel }) {
  return (
    <g className="lv-agent">
      <ellipse cx={0} cy={0} rx={11} ry={3} className="lv-agent-shadow" />
      <g className="lv-bob">
        <g className="lv-leg lv-leg-a">
          <rect x={-5} y={-16} width={4} height={16} rx={2} />
        </g>
        <g className="lv-leg lv-leg-b">
          <rect x={1} y={-16} width={4} height={16} rx={2} />
        </g>
        <rect
          x={-8}
          y={-31}
          width={16}
          height={17}
          rx={6}
          className="lv-agent-body"
        />
        <circle cx={0} cy={-37} r={8} className="lv-agent-body" />
        <rect
          x={-1}
          y={-41}
          width={10}
          height={7}
          rx={3.5}
          className="lv-agent-visor"
        />
        <circle cx={3} cy={-37.5} r={1.2} className="lv-agent-eye" />
        <circle cx={6.5} cy={-37.5} r={1.2} className="lv-agent-eye" />
        <path d="M0 -45 V -50" className="lv-agent-antenna" />
        <circle cx={0} cy={-51} r={1.8} className="lv-agent-tip" />
        {parcel && (
          <rect
            x={7}
            y={-27}
            width={9}
            height={9}
            rx={2}
            className="lv-parcel"
            data-parcel={parcel}
          />
        )}
      </g>
    </g>
  );
}

const WALKERS = [
  // route, seconds for the whole walk, start offset in seconds
  { route: "route-1", dur: 9, begin: 3 },
  { route: "route-1", dur: 9, begin: 8 },
  { route: "route-2", dur: 11, begin: 4 },
  { route: "route-2", dur: 11, begin: 10 },
  { route: "route-3", dur: 8, begin: 6 },
  { route: "route-4", dur: 12, begin: 5 },
] as const;

/** The agents waiting at the gateway door: three in a line, each holding a step that is still queued. */
const QUEUE = [
  { x: 686, delay: 0 },
  { x: 713, delay: 0.7 },
  { x: 740, delay: 1.4 },
] as const;

const FEET_Y = 612;

export function Agents() {
  // Only walk the routes that exist, so a route renamed in campus.tsx cannot leave a lone agent.
  const known = new Set(CAMPUS_ROUTES.map((route) => route.id));
  return (
    <g className="lv-agents">
      {QUEUE.map((place) => (
        <g
          key={place.x}
          transform={`translate(${place.x} ${FEET_Y})`}
          className="lv-idle"
          style={{ animationDelay: `${place.delay}s` }}
        >
          <Agent parcel="wait" />
        </g>
      ))}
      {/* At work: one with a finished step at the library, one beside the processor. */}
      <g transform={`translate(1385 ${FEET_Y})`} className="lv-idle">
        <Agent parcel="work" />
      </g>
      <g transform={`translate(1648 ${FEET_Y + 2})`} className="lv-idle">
        <Agent />
      </g>
      {WALKERS.filter((walker) => known.has(walker.route)).map((walker) => (
        <g
          key={`${walker.route}-${walker.begin}`}
          className="lv-walker"
          opacity={0}
        >
          <animateMotion
            dur={`${walker.dur}s`}
            begin={`${walker.begin}s`}
            repeatCount="indefinite"
            calcMode="linear"
          >
            <mpath href={`#${walker.route}`} />
          </animateMotion>
          <animate
            attributeName="opacity"
            dur={`${walker.dur}s`}
            begin={`${walker.begin}s`}
            repeatCount="indefinite"
            values="0;1;1;0"
            keyTimes="0;0.07;0.93;1"
          />
          <Agent parcel="work" />
        </g>
      ))}
    </g>
  );
}
