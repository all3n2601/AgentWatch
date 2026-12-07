"use client";

import * as React from "react";
import { usePathname } from "next/navigation";
import { AssistantChat } from "@/components/assistant-chat";
import { AssistantRail } from "@/components/shell/assistant-rail";

const RUN_PATH = /^\/runs\/([0-9a-f]{8})[0-9a-f-]{28}$/;

/** Starter questions for the page the member is on; a run's page asks about that run. */
function suggestionsFor(pathname: string): string[] {
  const run = RUN_PATH.exec(pathname)?.[1];
  if (run)
    return [
      `Why did run ${run} wait?`,
      `Which step of run ${run} queued longest?`,
    ];
  return [
    "Which of my recent runs failed?",
    "Which runs spent the largest share of step time waiting in a queue?",
    "How many runs are still in progress?",
  ];
}

/**
 * The investigation assistant of an enterprise member, in the shared frame so every enterprise
 * page has it and it keeps its open or closed state and its conversation while they move between
 * pages. It answers only from their own enterprise's runs (`/api/assistant` scopes it by their
 * session), and says so.
 */
export function MemberAssistant({ enabled }: { enabled: boolean }) {
  const pathname = usePathname();
  return (
    // Open on Home from 1440 px, where it is part of the layout and the scene still has room; a
    // slim tab on every other page and in a narrower window, which need the width. Once the member
    // opens or closes it, that choice holds on every page.
    <AssistantRail defaultOpen={pathname === "/" ? "extra-wide" : false}>
      <AssistantChat
        audience="member"
        enabled={enabled}
        suggestions={suggestionsFor(pathname)}
      />
    </AssistantRail>
  );
}
