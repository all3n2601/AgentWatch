import { STATION_ICONS, type StationKey } from "./station-icons";

// What each stage of a run records. The wording matches the app's measurement vocabulary: queue
// delay, execution wall time and process CPU time are separate readings and are never merged.
const STATIONS: readonly {
  key: StationKey;
  short: string;
  name: string;
  text: string;
  records: string;
}[] = [
  {
    key: "gateway",
    short: "Submit",
    name: "A step is submitted",
    text: "The clock starts when a step is ready to run. Everything until a worker picks it up is waiting, and it is recorded as queue delay.",
    records: "queue delay",
  },
  {
    key: "model",
    short: "Model",
    name: "The model answers",
    text: "Time inside the model call is execution wall time. It is shown as the step's own span, next to the wait that came before it.",
    records: "execution wall time",
  },
  {
    key: "retrieval",
    short: "Retrieval",
    name: "Retrieval looks things up",
    text: "Lookups against your documents or tools are separate steps with their own spans, so a slow search is not blamed on the model.",
    records: "step spans",
  },
  {
    key: "cpu",
    short: "Tool",
    name: "A tool does real work",
    text: "Process CPU time says how long the processor actually worked. A step that waited for most of its wall time shows that gap instead of looking busy.",
    records: "process CPU time",
  },
];

/**
 * One made-up run, one lane per stage, time running left to right. Amber is waiting, green is
 * working and the hatched block is time nothing measured: the same encoding as the page's bar and
 * as the app. Positions and lengths are percentages of the run.
 */
const TRACE: readonly {
  short: string;
  spans: readonly {
    kind: "queue" | "exec" | "gap";
    from: number;
    length: number;
  }[];
}[] = [
  { short: "Submit", spans: [{ kind: "queue", from: 0, length: 26 }] },
  {
    short: "Model",
    spans: [
      { kind: "queue", from: 26, length: 7 },
      { kind: "exec", from: 33, length: 32 },
    ],
  },
  {
    short: "Retrieval",
    spans: [
      { kind: "queue", from: 65, length: 4 },
      { kind: "exec", from: 69, length: 15 },
    ],
  },
  {
    short: "Tool",
    spans: [
      { kind: "queue", from: 84, length: 3 },
      { kind: "exec", from: 87, length: 9 },
      { kind: "gap", from: 96, length: 4 },
    ],
  },
];

export function JourneySection() {
  return (
    <section
      id="measure"
      className="lv-section lv-journey"
      aria-labelledby="lv-journey-title"
    >
      <div className="lv-journey-stage">
        <h2 id="lv-journey-title" className="lv-h2">
          Follow one run through four stages.
        </h2>
        {/* Scroll-driven only: the run moving along its stages. Hidden without motion support. */}
        <div className="lv-track" aria-hidden>
          <span className="lv-track-line" />
          <span className="lv-track-fill" />
          <span className="lv-track-dot" />
          {STATIONS.map((station) => (
            <span key={station.key} className="lv-track-stop">
              {STATION_ICONS[station.key]}
              <small className="lv-track-label">{station.short}</small>
            </span>
          ))}
        </div>
        <div className="lv-journey-body">
          <ol className="lv-stations">
            {STATIONS.map((station, index) => (
              <li key={station.key} className="lv-station">
                <span className="lv-station-icon">
                  {STATION_ICONS[station.key]}
                </span>
                <p className="lv-station-step">
                  Stage {index + 1} of {STATIONS.length}
                </p>
                <h3>{station.name}</h3>
                <p className="lv-station-text">{station.text}</p>
                <p className="lv-station-measures">records {station.records}</p>
              </li>
            ))}
          </ol>
          <div
            className="lv-trace"
            role="img"
            aria-label="An example run drawn as one lane per stage: queue wait first in each lane, then execution, with a short unmeasured gap at the end of the tool stage"
          >
            {TRACE.map((lane) => (
              <div key={lane.short} className="lv-trace-lane">
                <span className="lv-trace-name">{lane.short}</span>
                <span className="lv-trace-time">
                  {lane.spans.map((span) => (
                    <i
                      key={`${span.kind}-${span.from}`}
                      className="lv-span"
                      data-kind={span.kind}
                      style={
                        {
                          "--from": `${span.from}%`,
                          "--length": `${span.length}%`,
                        } as React.CSSProperties
                      }
                    />
                  ))}
                </span>
              </div>
            ))}
            <p className="lv-trace-note">
              One made-up run. Amber is waiting, green is working, hatched is
              time nothing measured.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
