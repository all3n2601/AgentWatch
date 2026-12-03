import {
  failureTone,
  type RoadTraffic,
  type StageFact,
  type StageId,
  type StageStatus,
} from "./campus-status";
import { stepCoverageText, stepsLowerBound } from "./live-home-view";
import type { LiveOverview } from "./live-overview";
import { formatQuantity } from "./measurement-format";

// What the enterprise Home's 3D campus shows for an enterprise's recorded live runs. Every
// value comes from the `LiveOverview` the page already loaded; nothing is simulated.
//
// A live run is recorded once, so it has no clean-replay baseline and its steps carry no
// excess-wait measurement. The campus therefore never colours a pipeline stage by "excess
// wait" (that is `campus-status.ts`, which reads dataset counts): the model, retrieval and
// tool stages show how many calls the sampled runs recorded, with no tone, and say so. Only
// the run-state share of completed versus failed runs is judged, and a live run has no task
// result, so nothing here is ever called "passed".

const count = (value: number) => formatQuantity(value, "count");
const percent = (share: number) => formatQuantity(share * 100, "percent");
const plural = (value: number, noun: string) =>
  `${noun}${value === 1 ? "" : "s"}`;

const NOT_JUDGED = "Not judged";
const UNAVAILABLE = "Unavailable";
const EXCESS_WAIT_UNMEASURED = "excess wait is not measured for live runs";

/** The legend caption; replaces the dataset campus's "Recorded in <release>, not live traffic". */
export const LIVE_CAMPUS_CAPTION =
  "Recorded runs, not live traffic, with excess wait not measured for live runs.";
/** The same caption once the buildings can be selected: one sentence, not a "·" suffix. */
export const LIVE_CAMPUS_INTERACTIVE_CAPTION =
  "Recorded runs, not live traffic, with excess wait not measured for live runs; select a building to see its counts.";

/** Bead kinds the live roads can carry (see `liveCampusTraffic`), with what each stands for. */
export const LIVE_LEGEND_ITEMS = [
  { id: "normal", label: "Run or step" },
  { id: "failed", label: "Failed run" },
] as const;

/** The widest model name a campus label shows; the full name is in the page header. */
const MODEL_LABEL_MAX_CHARACTERS = 28;

const callStages = {
  model: { name: "Model runtime", type: "model_call", noun: "model call" },
  retrieval: { name: "Retrieval", type: "retrieval", noun: "retrieval call" },
  cpuTool: { name: "CPU tool", type: "tool", noun: "tool call" },
} as const;

/** "at least" is added to a count that unread runs or steps may still raise. */
const bounded = (value: string, lowerBound: boolean) =>
  lowerBound ? `at least ${value}` : value;

/**
 * Step figures count only the sampled runs whose steps were read. They are a lower bound when
 * some sampled run was not read, or when steps wait for a revision that has not arrived.
 */
function stepFiguresAreLowerBound(overview: LiveOverview): boolean {
  const { steps, scope } = overview;
  return (
    steps.available &&
    (stepsLowerBound(steps.value) ||
      scope.stepRunsCovered < scope.stepRunsSampled)
  );
}

/** "5 of 20 sampled runs" when some were not read, else "20 sampled runs". */
function sampledRunsText(scope: LiveOverview["scope"]): string {
  const sampled = `${count(scope.stepRunsSampled)} sampled ${plural(scope.stepRunsSampled, "run")}`;
  return scope.stepRunsCovered < scope.stepRunsSampled
    ? `${count(scope.stepRunsCovered)} of ${sampled}`
    : sampled;
}

/** The fact that names which runs a step figure covers, in the scope line's own words. */
function stepFiguresFrom(overview: LiveOverview): StageFact {
  const { selected, scope } = overview;
  return {
    label: "Step figures from",
    value: stepCoverageText(
      scope,
      selected.label === null ? null : cutLabel(selected.displayName),
    ),
  };
}

function callStage(
  id: keyof typeof callStages,
  overview: LiveOverview,
): StageStatus {
  const { steps } = overview;
  const { name, type, noun } = callStages[id];
  const callsLabel = `${noun[0].toUpperCase()}${noun.slice(1)}s`;
  if (!steps.available)
    return {
      id,
      name,
      tone: null,
      statusWord: UNAVAILABLE,
      summary: `Unavailable: step details could not be read; ${EXCESS_WAIT_UNMEASURED}`,
      facts: [
        { label: callsLabel, value: UNAVAILABLE },
        { label: "Excess wait", value: UNAVAILABLE },
      ],
    };
  const calls = steps.value.byType.find((entry) => entry.id === type)?.value;
  const lowerBound = stepFiguresAreLowerBound(overview);
  // A call type the snapshot never listed is not a measured zero.
  if (calls === undefined)
    return {
      id,
      name,
      tone: null,
      statusWord: UNAVAILABLE,
      summary: `Unavailable: ${noun} counts were not reported; ${EXCESS_WAIT_UNMEASURED}`,
      facts: [
        { label: callsLabel, value: UNAVAILABLE },
        { label: "Excess wait", value: UNAVAILABLE },
      ],
    };
  const shown = bounded(count(calls), lowerBound);
  return {
    id,
    name,
    tone: null,
    statusWord: NOT_JUDGED,
    summary: `${shown} ${plural(calls, noun)} recorded across ${sampledRunsText(overview.scope)}; ${EXCESS_WAIT_UNMEASURED}`,
    facts: [
      { label: callsLabel, value: shown },
      stepFiguresFrom(overview),
      { label: "Excess wait", value: UNAVAILABLE },
    ],
  };
}

/** Completed or failed runs: the denominator of the failed share. */
const finishedRuns = (states: LiveOverview["states"]) =>
  states.completed + states.failed;

function completeStage(states: LiveOverview["states"]): StageStatus {
  const finished = finishedRuns(states);
  const stateFacts = [
    { label: "Completed", value: count(states.completed) },
    { label: "Failed", value: count(states.failed) },
    { label: "Cancelled", value: count(states.cancelled) },
    { label: "In progress", value: count(states.inProgress) },
  ];
  if (finished === 0)
    return {
      id: "complete",
      name: "Complete",
      tone: null,
      statusWord: NOT_JUDGED,
      summary:
        "No run has completed or failed yet, so there is no failed share to judge",
      facts: stateFacts,
    };
  const share = states.failed / finished;
  const leftOut = [
    states.cancelled > 0 ? `${count(states.cancelled)} cancelled` : null,
    states.inProgress > 0 ? `${count(states.inProgress)} in progress` : null,
  ].filter((part): part is string => part !== null);
  return {
    id: "complete",
    name: "Complete",
    tone: failureTone(share),
    summary: `${count(states.failed)} of ${count(finished)} finished runs failed`,
    facts: [
      ...stateFacts,
      { label: "Failed share of finished runs", value: percent(share) },
      ...(leftOut.length > 0
        ? [{ label: "Left out of that share", value: leftOut.join(" · ") }]
        : []),
    ],
  };
}

function gatewayStage(overview: LiveOverview): StageStatus {
  const { runsListed } = overview.scope;
  const facts = [
    { label: "Runs listed", value: count(runsListed) },
    {
      label: "Runs in the selected group",
      value: count(overview.selected.runs),
    },
  ];
  if (overview.steps.available)
    facts.push(
      {
        label: "Steps recorded",
        value: bounded(
          count(overview.steps.value.total),
          stepFiguresAreLowerBound(overview),
        ),
      },
      stepFiguresFrom(overview),
    );
  return {
    id: "gateway",
    name: "Agent gateway",
    tone: "info",
    // The newest runs the page listed, not every run the enterprise recorded.
    summary: `${count(runsListed)} ${plural(runsListed, "run")} listed`,
    facts,
  };
}

/** Status for each building, from the live overview's recorded counts. */
export function liveCampusStages(
  overview: LiveOverview,
): Record<StageId, StageStatus> {
  return {
    gateway: gatewayStage(overview),
    model: callStage("model", overview),
    retrieval: callStage("retrieval", overview),
    cpuTool: callStage("cpuTool", overview),
    complete: completeStage(overview.states),
  };
}

const PLAIN_BEADS: RoadTraffic = {
  base: "normal",
  flag: "normal",
  flagShare: 0,
};

/**
 * Traffic on each road, keyed by the road ids in `lib/overview-campus-3d.json`. The middle
 * roads are plain because excess wait is not measured for live runs; the exit road flags the
 * failed share of finished runs (cancelled and in-progress runs are not drawn as either).
 */
export function liveCampusTraffic(
  overview: LiveOverview,
): Record<string, RoadTraffic> {
  const finished = finishedRuns(overview.states);
  return {
    ingress: PLAIN_BEADS,
    model: PLAIN_BEADS,
    retrieval: PLAIN_BEADS,
    tool: PLAIN_BEADS,
    egress: {
      base: "normal",
      flag: "failed",
      flagShare: finished === 0 ? 0 : overview.states.failed / finished,
    },
  };
}

function cutLabel(name: string) {
  const characters = Array.from(name);
  return characters.length <= MODEL_LABEL_MAX_CHARACTERS
    ? name
    : `${characters.slice(0, MODEL_LABEL_MAX_CHARACTERS).join("")}…`;
}

/** The text on each building's chip. */
export function liveCampusLabels(
  overview: LiveOverview,
): Record<StageId, string> {
  const { displayName, runs } = overview.selected;
  return {
    gateway: "Agent gateway",
    model: `${cutLabel(displayName)} · ${count(runs)} ${plural(runs, "run")}`,
    retrieval: "Retrieval",
    cpuTool: "CPU tool",
    complete: "Complete",
  };
}
