"use client";

import * as React from "react";
import { Pencil, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { saveEnterpriseProfileAction } from "@/lib/admin-actions";
import {
  CHAPTERS,
  checkedProfileEdit,
  emptyDraft,
  profileToDraft,
  setPath,
  type ChapterId,
  type Draft,
  type Errors,
} from "@/lib/enterprise-draft";
import type { EnterpriseProfile } from "@/lib/enterprise-profile";
import { AdminAlert } from "../admin-alert";
import {
  CompanyChapter,
  InfrastructureChapter,
  LimitsChapter,
  PeopleChapter,
  WorkloadsChapter,
} from "../onboarding/chapters";

type EditableChapter = Exclude<ChapterId, "review">;

const EDITABLE = CHAPTERS.filter(
  (chapter): chapter is (typeof CHAPTERS)[number] & { id: EditableChapter } =>
    chapter.id !== "review",
);

/** The chapter a field path ("limits.max_active_keys") belongs to. */
function chapterOfPath(path: string): EditableChapter {
  const section = path.split(".")[0];
  return EDITABLE.some((chapter) => chapter.id === section)
    ? (section as EditableChapter)
    : "company";
}

/**
 * Edits the declared profile of an existing enterprise in a drawer, with the same chapters as the
 * new-enterprise flow. What is typed is checked here and again by the server action; the worker
 * refuses the save if another admin saved a newer profile after this one was read, and the editor
 * says so instead of overwriting it. Declared, not measured, and not enforced.
 */
export function ProfileEditor({
  enterpriseId,
  name,
  profile,
  updatedAt,
}: {
  enterpriseId: string;
  name: string;
  /** The saved profile, or null when none was declared. */
  profile: EnterpriseProfile | null;
  updatedAt: string | null;
}) {
  const [open, setOpen] = React.useState(false);
  const [draft, setDraft] = React.useState<Draft>(() =>
    profile ? profileToDraft(profile) : emptyDraft(),
  );
  const [chapter, setChapter] = React.useState<EditableChapter>("company");
  const [errors, setErrors] = React.useState<Errors>({});
  const [pending, startSave] = React.useTransition();
  const [failure, setFailure] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);

  function openEditor() {
    // Every opening starts from what is saved now, so a discarded edit never lingers.
    setDraft(profile ? profileToDraft(profile) : emptyDraft());
    setErrors({});
    setFailure(null);
    setChapter("company");
    setNotice(null);
    setOpen(true);
  }

  function set(path: string, value: unknown) {
    setDraft((current) => setPath(current, path, value));
    setFailure(null);
  }

  function save() {
    const checked = checkedProfileEdit(draft);
    if (!checked.ok) {
      setErrors(checked.errors);
      setChapter(chapterOfPath(Object.keys(checked.errors)[0]));
      setFailure("Fix the highlighted fields, then save again.");
      return;
    }
    setErrors({});
    setFailure(null);
    startSave(async () => {
      const result = await saveEnterpriseProfileAction(
        enterpriseId,
        checked.profile,
        updatedAt,
      );
      if (result.status === "ok") {
        setOpen(false);
        setNotice(result.message);
      } else setFailure(result.message);
    });
  }

  const flagged = new Set(Object.keys(errors).map(chapterOfPath));
  const shared = { draft, set, errors };
  return (
    <>
      <Button
        type="button"
        variant="glass"
        size="pill"
        onClick={openEditor}
        aria-haspopup="dialog"
      >
        {profile ? <Pencil aria-hidden /> : <Plus aria-hidden />}
        {profile ? "Edit profile" : "Add profile"}
        <span className="sr-only"> for {name}</span>
      </Button>
      <p
        role="status"
        aria-live="polite"
        className={notice ? "text-sm text-ink" : "sr-only"}
      >
        {notice}
      </p>
      <Sheet
        open={open}
        onOpenChange={(next) => {
          if (!next && !pending) setOpen(false);
        }}
      >
        <SheetContent
          side="right"
          className="w-full gap-0 sm:max-w-3xl"
          onInteractOutside={(event) => {
            if (pending) event.preventDefault();
          }}
        >
          <SheetHeader className="shrink-0 border-b border-line">
            <SheetTitle>
              {profile ? "Edit declared profile" : "Add a declared profile"}
            </SheetTitle>
            <SheetDescription>
              What you declare about {name}. It is recorded, not measured, and
              the limits are not enforced. If another admin saves first, you are
              asked to reopen this and see theirs.
            </SheetDescription>
          </SheetHeader>
          <Tabs
            value={chapter}
            onValueChange={(next) => setChapter(next as EditableChapter)}
            className="min-h-0 flex-1 gap-0"
          >
            <TabsList
              variant="underline"
              aria-label="Profile sections"
              className="shrink-0 px-4"
            >
              {EDITABLE.map((item) => (
                <TabsTrigger key={item.id} value={item.id} className="gap-1.5">
                  {item.title}
                  {flagged.has(item.id) && (
                    <span
                      aria-label="has a problem"
                      className="size-2 rounded-full bg-danger-solid"
                    />
                  )}
                </TabsTrigger>
              ))}
            </TabsList>
            <div className="min-h-0 flex-1 overflow-y-auto p-4">
              <TabsContent value="company">
                <CompanyChapter {...shared} hideIdentity />
              </TabsContent>
              <TabsContent value="people">
                <PeopleChapter {...shared} hideInvitees />
              </TabsContent>
              <TabsContent value="infrastructure">
                <InfrastructureChapter {...shared} />
              </TabsContent>
              <TabsContent value="workloads">
                <WorkloadsChapter {...shared} />
              </TabsContent>
              <TabsContent value="limits">
                <LimitsChapter {...shared} />
              </TabsContent>
            </div>
          </Tabs>
          <SheetFooter className="shrink-0 gap-2 border-t border-line sm:flex-row sm:items-center sm:justify-end">
            {failure && (
              <div className="min-w-0 sm:mr-auto">
                <AdminAlert role="alert">{failure}</AdminAlert>
              </div>
            )}
            <Button
              type="button"
              variant="glass"
              size="pill"
              disabled={pending}
              onClick={() => setOpen(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="brand"
              size="pill"
              disabled={pending}
              aria-busy={pending}
              onClick={save}
            >
              {pending ? "Saving" : "Save profile"}
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>
    </>
  );
}
