import { Download, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TONE_SURFACE } from "@/components/ui/status-badge";
import {
  EXAMPLE_FILENAME,
  environmentCommands,
  EXAMPLE_SOURCE,
  checksumCommands,
  installCommands,
  RUN_COMMAND,
} from "@/lib/sdk-snippets";
import type { SdkWheelResult } from "@/lib/sdk-wheel-core";
import { cn } from "@/lib/utils";
import { CopyButton } from "./copy-button";

/** The route that serves the wheel (app/api/sdk/wheel/route.ts). */
const DOWNLOAD_PATH = "/api/sdk/wheel";
/** The SDK keys tab; a full navigation, because the tab state lives in the settings form. */
const KEYS_TAB_PATH = "/settings?view=keys";

/** One command or script: selectable text in a labelled region that scrolls on its own. */
function Snippet({
  label,
  text,
  maxHeightClass,
  caption,
}: {
  label: string;
  text: string;
  maxHeightClass?: string;
  /** Visible text above the command, for a command that applies to one system. */
  caption?: string;
}) {
  return (
    <div className="space-y-2">
      {caption ? <p className="text-sm text-ink-muted">{caption}</p> : null}
      <div
        role="region"
        aria-label={`${label}, scrolls when long`}
        tabIndex={0}
        className={cn(
          "glass-inset overflow-auto rounded-xl focus-visible:ring-[3px] focus-visible:ring-brand/40 focus-visible:outline-none",
          maxHeightClass,
        )}
      >
        <pre className="px-3.5 py-3 font-mono text-[13px] leading-relaxed text-ink">
          {text}
        </pre>
      </div>
      <CopyButton value={text} what={label} />
    </div>
  );
}

function Unavailable({
  result,
}: {
  result: Extract<SdkWheelResult, { ok: false }>;
}) {
  return (
    <p
      role="alert"
      className={cn(
        "flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm",
        result.kind === "not_built" ? TONE_SURFACE.info : TONE_SURFACE.warning,
      )}
    >
      <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span className="min-w-0 [overflow-wrap:anywhere]">{result.message}</span>
    </p>
  );
}

function Facts({ wheel }: { wheel: Extract<SdkWheelResult, { ok: true }> }) {
  return (
    <dl className="divide-y divide-line text-sm">
      <div className="grid gap-x-4 gap-y-1 py-2.5 grid-cols-[minmax(0,1fr)] sm:grid-cols-[10rem_minmax(0,1fr)]">
        <dt className="text-ink-muted">Version</dt>
        <dd className="min-w-0 text-ink tabular-nums">{wheel.version}</dd>
      </div>
      <div className="grid gap-x-4 gap-y-1 py-2.5 grid-cols-[minmax(0,1fr)] sm:grid-cols-[10rem_minmax(0,1fr)]">
        <dt className="text-ink-muted">Python</dt>
        <dd className="min-w-0 text-ink">
          <span className="font-mono">{wheel.requiresPython}</span>{" "}
          <span className="text-ink-muted">
            (the wheel{"’"}s own requirement)
          </span>
        </dd>
      </div>
      <div className="grid gap-x-4 gap-y-1 py-2.5 grid-cols-[minmax(0,1fr)] sm:grid-cols-[10rem_minmax(0,1fr)]">
        <dt className="text-ink-muted">File</dt>
        <dd className="min-w-0 text-ink [overflow-wrap:anywhere]">
          {wheel.filename}{" "}
          <span className="text-ink-muted tabular-nums">
            ({wheel.sizeBytes.toLocaleString("en-US")} bytes)
          </span>
        </dd>
      </div>
      <div className="grid gap-x-4 gap-y-1 py-2.5 grid-cols-[minmax(0,1fr)] sm:grid-cols-[10rem_minmax(0,1fr)]">
        <dt className="text-ink-muted">Built from</dt>
        <dd className="min-w-0 text-ink [overflow-wrap:anywhere]">
          <span className="font-mono">{wheel.builtFromCommit}</span>{" "}
          <span className="text-ink-muted">(as recorded by the build)</span>
        </dd>
      </div>
      <div className="grid gap-x-4 gap-y-2 py-2.5 grid-cols-[minmax(0,1fr)] sm:grid-cols-[10rem_minmax(0,1fr)]">
        <dt className="text-ink-muted">SHA-256</dt>
        <dd className="min-w-0 space-y-2">
          <div
            role="region"
            aria-label="SDK wheel SHA-256, scrolls when narrow"
            tabIndex={0}
            className="glass-inset overflow-x-auto rounded-xl focus-visible:ring-[3px] focus-visible:ring-brand/40 focus-visible:outline-none"
          >
            <code
              data-testid="sdk-sha256"
              className="block px-3.5 py-3 font-mono text-[13px] whitespace-nowrap text-ink select-all"
            >
              {wheel.sha256}
            </code>
          </div>
          <CopyButton value={wheel.sha256} what="the SHA-256" />
        </dd>
      </div>
    </dl>
  );
}

/**
 * The SDK tab: the wheel this server offers, how to install it and how to record a first run.
 * `wheel` is the verified result of reading `AGENTWATCH_SDK_DIR`; nothing is shown as
 * downloadable unless the server's own check of the file against its manifest just passed.
 */
export function SdkPanel({
  wheel,
  apiAddress,
}: {
  wheel: SdkWheelResult;
  /** The operator-set `AGENTWATCH_SDK_API_URL` (validated), or null when none is configured. */
  apiAddress: string | null;
}) {
  if (!wheel.ok) return <Unavailable result={wheel} />;
  const install = installCommands(wheel.filename);
  const checksum = checksumCommands(wheel.filename);
  return (
    <div className="space-y-6">
      <p className="text-sm text-ink-muted">
        The AgentWatch Python SDK records runs from your own code into your
        enterprise. Download it, create a key for it, and run the example.
      </p>

      <section aria-labelledby="sdk-package" className="space-y-3">
        <h3 id="sdk-package" className="text-base font-semibold text-ink">
          The package
        </h3>
        <Facts wheel={wheel} />
        <Button
          asChild
          variant="brand"
          size="pill"
          className="h-auto min-h-11 max-w-full py-2.5 text-left whitespace-normal [overflow-wrap:anywhere]"
        >
          <a href={DOWNLOAD_PATH} download={wheel.filename}>
            <Download aria-hidden />
            Download {wheel.filename}
          </a>
        </Button>
        <p className="text-sm text-ink-muted">
          The server checked this file against its build manifest just now and
          checks it again on every download. That catches a damaged or stale
          file; it is not a signature, so it does not prove who built the
          package. The same commit, build clock, uv and pinned build backend
          give the same checksum, and a different toolchain can give different
          bytes. After downloading, the command for your system should print the
          value above.
        </p>
        <Snippet
          caption="Linux"
          label="the Linux checksum command"
          text={checksum.linux}
        />
        <Snippet
          caption="macOS"
          label="the macOS checksum command"
          text={checksum.macos}
        />
        <Snippet
          caption="Windows PowerShell"
          label="the Windows PowerShell checksum command"
          text={checksum.windows}
        />
      </section>

      <section aria-labelledby="sdk-install" className="space-y-3">
        <h3 id="sdk-install" className="text-base font-semibold text-ink">
          1. Install it
        </h3>
        <p className="text-sm text-ink-muted">
          From the folder holding the downloaded file, in the environment you
          run your code in. Either command works.
        </p>
        <Snippet label="the pip install command" text={install.pip} />
        <Snippet label="the uv install command" text={install.uv} />
      </section>

      <section aria-labelledby="sdk-first-run" className="space-y-3">
        <h3 id="sdk-first-run" className="text-base font-semibold text-ink">
          2. Record your first run
        </h3>
        <ol className="list-decimal space-y-3 pl-5 text-sm text-ink">
          <li>
            Create a key on the{" "}
            <a
              href={KEYS_TAB_PATH}
              className="inline-flex min-h-11 items-center text-brand-ink underline underline-offset-4"
            >
              SDK keys tab
            </a>{" "}
            and copy it when it is shown. It is shown once.
          </li>
          <li>
            Save the example below as <code>{EXAMPLE_FILENAME}</code>.
          </li>
          <li>
            Set the API address and your key, then run it.{" "}
            {apiAddress === null
              ? "Your administrator gives you the API address; replace the placeholder with it. "
              : "Your administrator set the API address below. "}
            Use the key from step 1 and never put it in code or commit it.
          </li>
        </ol>
        <Snippet
          label={`the example script ${EXAMPLE_FILENAME}`}
          text={EXAMPLE_SOURCE}
          maxHeightClass="max-h-80"
        />
        <Snippet
          label="the environment variables"
          text={environmentCommands(apiAddress)}
        />
        <Snippet label="the run command" text={RUN_COMMAND} />
        <p className="text-sm text-ink-muted">
          The run appears under your enterprise on Runs and Live. The model
          label is optional and is recorded with the run{"’"}s registration;
          Home groups your runs by it, and a run without one is listed as
          {"“"}No model recorded{"”"}. If the key is wrong or revoked, the
          script prints a message that names the setting to check, never the
          key.
        </p>
      </section>
    </div>
  );
}

/** Shown while the server reads and checks the wheel. */
export function SdkPanelSkeleton() {
  return (
    <p
      role="status"
      aria-live="polite"
      className="glass-inset rounded-xl px-4 py-6 text-center text-sm text-ink-muted"
    >
      Checking the SDK package
    </p>
  );
}
