"use client";

import * as React from "react";
import Link from "next/link";
import { ArrowLeft, ArrowRight, CheckCircle2, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { createEnterpriseWithProfileAction } from "@/lib/admin-actions";
import type { NewEnterpriseResult } from "@/lib/admin-actions-core";
import {
  CHAPTERS,
  checkedProfile,
  emptyDraft,
  parseInvitees,
  restoreDraft,
  setPath,
  slugFrom,
  validateChapter,
  chapterSummary,
  type ChapterId,
  type Draft,
  type Errors,
} from "@/lib/enterprise-draft";
import { ADMIN_PATHS, routes } from "@/lib/routes";
import { LinkNotice } from "../link-notice";
import type { RevealedLink } from "../use-revealed-link";
import {
  CompanyChapter,
  InfrastructureChapter,
  LimitsChapter,
  PeopleChapter,
  ReviewChapter,
  WorkloadsChapter,
} from "./chapters";
import { LiveCard, StoryboardStrip, type ChapterState } from "./storyboard";

const STORAGE_KEY = "aw-new-enterprise-draft-v1";

/** Why each chapter is asked, in one line under its title. */
const WHY: Record<ChapterId, string> = {
  company:
    "The name and slug are required; the rest helps your team recognise the account.",
  people: "Who to call, and who is invited to sign in. Nobody is emailed.",
  infrastructure:
    "The machines the enterprise runs on, so its GPU capacity is on record next to what it actually runs.",
  workloads: "What they run on it, and how much.",
  limits: "What the account is allowed. These are recorded, not enforced yet.",
  review: "Check the whole story, then create it.",
};

type Saved = { draft: Draft; step: ChapterId; visited: ChapterId[] };

function loadSaved(): Saved | null {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null) return null;
    const { draft, step, visited } = parsed as Record<string, unknown>;
    const restored = restoreDraft(draft);
    if (!restored) return null;
    const known = (value: unknown): value is ChapterId =>
      CHAPTERS.some((chapter) => chapter.id === value);
    return {
      draft: restored,
      step: known(step) ? step : "company",
      visited: Array.isArray(visited) ? visited.filter(known) : [],
    };
  } catch {
    return null;
  }
}

function saveDraft(saved: Saved | null) {
  try {
    if (saved)
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(saved));
    else window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // The draft is a convenience; without storage the flow still works, it just is not kept.
  }
}

/** The chapter a server-side problem belongs to. */
function chapterOfField(field: string | undefined, draft: Draft): ChapterId {
  if (field === "name" || field === "slug") return "company";
  if (field === "invitees") return "people";
  if (field === "profile")
    return (
      CHAPTERS.find(
        (chapter) =>
          chapter.id !== "review" &&
          Object.keys(validateChapter(draft, chapter.id)).length > 0,
      )?.id ?? "review"
    );
  return "review";
}

export function EnterpriseWizard() {
  // Read once on the client: the page loads this component without server rendering, so the
  // saved draft is what the first paint shows and nothing has to be swapped in afterwards.
  const [initial] = React.useState(loadSaved);
  const [draft, setDraft] = React.useState<Draft>(
    () => initial?.draft ?? emptyDraft(),
  );
  const [step, setStep] = React.useState<ChapterId>(initial?.step ?? "company");
  const [visited, setVisited] = React.useState<ChapterId[]>(
    initial?.visited ?? [],
  );
  const [attempted, setAttempted] = React.useState<ChapterId[]>([]);
  const [pending, setPending] = React.useState(false);
  const [failure, setFailure] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<NewEnterpriseResult | null>(null);
  const [links, setLinks] = React.useState<RevealedLink[]>([]);
  const headingRef = React.useRef<HTMLHeadingElement>(null);
  const firstRender = React.useRef(true);

  React.useEffect(() => {
    if (result?.status === "ok") return;
    saveDraft({ draft, step, visited });
  }, [draft, step, visited, result]);

  // Move to the new chapter's heading, so a keyboard or screen-reader user starts at its top.
  React.useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    headingRef.current?.focus();
  }, [step]);

  // An invite link is a one-time secret: it must not outlive the page.
  React.useEffect(() => {
    const forget = () => setLinks([]);
    window.addEventListener("pagehide", forget);
    return () => window.removeEventListener("pagehide", forget);
  }, []);

  const index = CHAPTERS.findIndex((chapter) => chapter.id === step);
  const errors: Errors = attempted.includes(step)
    ? validateChapter(draft, step)
    : {};

  function set(path: string, value: unknown) {
    setDraft((current) => {
      let next = setPath(current, path, value);
      // The slug follows the name until the admin writes their own.
      if (path === "name" && typeof value === "string") {
        const followed =
          current.slug === "" || current.slug === slugFrom(current.name);
        if (followed) next = { ...next, slug: slugFrom(value) };
      }
      return next;
    });
    setFailure(null);
  }

  function goTo(target: ChapterId) {
    setVisited((seen) => (seen.includes(step) ? seen : [...seen, step]));
    setStep(target);
    setFailure(null);
  }

  function next() {
    setAttempted((seen) => (seen.includes(step) ? seen : [...seen, step]));
    if (Object.keys(validateChapter(draft, step)).length > 0) return;
    goTo(CHAPTERS[Math.min(index + 1, CHAPTERS.length - 1)].id);
  }

  async function create() {
    setAttempted(CHAPTERS.map((chapter) => chapter.id));
    const checked = checkedProfile(draft);
    if (!checked.ok) {
      setFailure(null);
      return;
    }
    setPending(true);
    setFailure(null);
    try {
      const outcome = await createEnterpriseWithProfileAction({
        name: draft.name,
        slug: draft.slug,
        profile: checked.profile,
        invitees: parseInvitees(draft.invitees).emails,
      });
      if (outcome.status === "error") {
        setFailure(outcome.message);
        setStep(chapterOfField(outcome.field, draft));
        return;
      }
      saveDraft(null);
      setLinks(
        outcome.invites.flatMap((invite) =>
          invite.status === "ok"
            ? [
                {
                  kind: "invite" as const,
                  link: invite.link,
                  email: invite.email,
                  expiresAt: invite.expiresAt,
                },
              ]
            : [],
        ),
      );
      setResult(outcome);
    } catch {
      setFailure(
        "The enterprise could not be created just now. Nothing was saved; try again in a moment.",
      );
    } finally {
      setPending(false);
    }
  }

  if (result?.status === "ok")
    return (
      <Created
        result={result}
        links={links}
        onDismiss={(email) =>
          setLinks((shown) => shown.filter((link) => link.email !== email))
        }
        onAnother={() => {
          setDraft(emptyDraft());
          setStep("company");
          setVisited([]);
          setAttempted([]);
          setLinks([]);
          setResult(null);
        }}
      />
    );

  const reviewErrors =
    visited.includes("review") || step === "review"
      ? validateChapter(draft, "review")
      : {};
  const states = Object.fromEntries(
    CHAPTERS.map((chapter): [ChapterId, ChapterState] => {
      if (chapter.id === step) return [chapter.id, "current"];
      if (!visited.includes(chapter.id)) return [chapter.id, "todo"];
      if (chapter.id === "review")
        return [
          chapter.id,
          Object.keys(reviewErrors).length ? "error" : "done",
        ];
      if (Object.keys(validateChapter(draft, chapter.id)).length > 0)
        return [chapter.id, "error"];
      return [
        chapter.id,
        chapterSummary(draft, chapter.id) ? "done" : "skipped",
      ];
    }),
  ) as Record<ChapterId, ChapterState>;

  const props = { draft, set, errors };
  const last = step === "review";
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[16rem_minmax(0,1fr)] xl:grid-cols-[16rem_minmax(0,1fr)_21rem]">
      <StoryboardStrip draft={draft} states={states} onSelect={goTo} />
      <section
        aria-labelledby="chapter-heading"
        className="glass-panel min-w-0 rounded-3xl p-5 sm:p-6"
      >
        <form
          key={step}
          noValidate
          className="aw-slide space-y-5"
          onSubmit={(event) => {
            event.preventDefault();
            if (last) void create();
            else next();
          }}
        >
          <header className="space-y-1">
            <p className="text-xs font-semibold tracking-wide text-ink-muted uppercase">
              Chapter {index + 1} of {CHAPTERS.length}
            </p>
            <h2
              id="chapter-heading"
              ref={headingRef}
              tabIndex={-1}
              className="text-xl font-semibold text-ink outline-none"
            >
              {CHAPTERS[index].title}
            </h2>
            <p className="text-sm text-ink-muted">{WHY[step]}</p>
          </header>

          {failure && (
            <div
              role="alert"
              className="rounded-2xl border border-danger-line bg-danger-soft p-4 text-sm font-medium text-danger"
            >
              {failure}
            </div>
          )}

          {step === "company" && <CompanyChapter {...props} />}
          {step === "people" && <PeopleChapter {...props} />}
          {step === "infrastructure" && <InfrastructureChapter {...props} />}
          {step === "workloads" && <WorkloadsChapter {...props} />}
          {step === "limits" && <LimitsChapter {...props} />}
          {last && (
            <ReviewChapter draft={draft} errors={reviewErrors} onEdit={goTo} />
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
            <div className="flex items-center gap-2">
              <Button asChild variant="glass" size="pill">
                <Link href={ADMIN_PATHS.admin}>Cancel</Link>
              </Button>
              {index > 0 && (
                <Button
                  type="button"
                  variant="glass"
                  size="pill"
                  onClick={() => goTo(CHAPTERS[index - 1].id)}
                >
                  <ArrowLeft aria-hidden />
                  Back
                </Button>
              )}
            </div>
            <Button type="submit" disabled={pending} aria-busy={pending}>
              {last ? (
                <>
                  <Sparkles aria-hidden />
                  {pending ? "Creating" : "Create enterprise"}
                </>
              ) : (
                <>
                  Continue
                  <ArrowRight aria-hidden />
                </>
              )}
            </Button>
          </div>
        </form>
      </section>
      <aside className="min-w-0 lg:col-span-2 xl:col-span-1 xl:sticky xl:top-0">
        <LiveCard draft={draft} />
      </aside>
    </div>
  );
}

function Created({
  result,
  links,
  onDismiss,
  onAnother,
}: {
  result: Extract<NewEnterpriseResult, { status: "ok" }>;
  links: RevealedLink[];
  onDismiss: (email: string) => void;
  onAnother: () => void;
}) {
  const failed = result.invites.filter((invite) => invite.status === "error");
  return (
    <section
      aria-labelledby="created-heading"
      className="glass-panel aw-rise mx-auto max-w-3xl space-y-5 rounded-3xl p-6"
    >
      <div className="flex items-start gap-4">
        <CheckCircle2
          className="aw-pop size-10 shrink-0 text-brand-strong"
          aria-hidden
        />
        <div className="space-y-1">
          <h2 id="created-heading" className="text-xl font-semibold text-ink">
            {result.message}
          </h2>
          <p className="text-sm text-ink-muted">
            Its declared profile is saved. You can open it now, or create
            another.
          </p>
        </div>
      </div>
      {failed.length > 0 && (
        <div
          role="alert"
          className="space-y-1 rounded-2xl border border-danger-line bg-danger-soft p-4 text-sm text-danger"
        >
          <p className="font-semibold">
            {failed.length === 1
              ? "One invitation could not be created."
              : `${failed.length} invitations could not be created.`}{" "}
            The enterprise exists; invite these people from its page.
          </p>
          <ul className="list-disc pl-5">
            {failed.map((invite) => (
              <li key={invite.email}>
                {invite.email}: {invite.status === "error" && invite.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {links.map((revealed) => (
        <LinkNotice
          key={revealed.email}
          revealed={revealed}
          onDismiss={() => onDismiss(revealed.email)}
        />
      ))}
      <div className="flex flex-wrap gap-2">
        <Button asChild>
          <Link href={routes.adminEnterprise(result.enterpriseId)}>
            Open {result.name}
          </Link>
        </Button>
        <Button asChild variant="glass" size="pill">
          <Link href={ADMIN_PATHS.admin}>Back to enterprises</Link>
        </Button>
        <Button type="button" variant="glass" size="pill" onClick={onAnother}>
          Create another
        </Button>
      </div>
    </section>
  );
}
