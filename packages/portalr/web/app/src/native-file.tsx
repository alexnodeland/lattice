/**
 * What is done with a native file wherever it is shown (portalr ADR-0048): who has it, checking it
 * out and in, a download, and what each version changed in its words. Every read goes through
 * native files' routes, as the signed-in person: a download is saved from a `Blob`, so the app's
 * policy gains nothing for it.
 */

import {
  type createQueries,
  deploymentAt,
  type FilesApi,
  type Names,
  useEnabled,
  usePeople,
} from "@portalr/client";
import { changes } from "@portalr/client/diff";
import { Alert, Diff, Disclosure, FileHolder, type Holder } from "@portalr/ui";
import { useQueries } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { CheckOut, editorAt, type Place, type Said } from "./check-out";
import { useEditing } from "./editing";
import type { Native } from "./native";

type Queries = ReturnType<typeof createQueries>;
type Lease = FilesApi.components["schemas"]["Lease"];

/** How many pages are shown at first, and how many more each time more are asked for. */
export const PAGES_AT_ONCE = 4;

/** The user a lease's check-out is a person's, by their id, if it is a person's. */
export const userOf = (lease: Lease | null | undefined): string | undefined =>
  lease?.checked_out_by?.match(/^user:(.+)$/s)?.[1];

/**
 * Who has a file, as the reader reads it: their own check-out, someone else's by name, or an
 * agent's edit, which names no one.
 */
export function holderOf(lease: Lease | null, me: string, names: Names): Holder {
  if (lease === null) {
    return { kind: "free" };
  }
  if (lease.checked_out_by === null) {
    return { kind: "agent" };
  }
  const user = userOf(lease);
  if (user === me) {
    return { kind: "you", until: lease.expires_at };
  }
  // Another participant, such as an external agent's client, by what follows its kind.
  const who = user === undefined ? lease.checked_out_by.replace(/^[^:]*:/, "") : names(user);
  return { kind: "person", who, until: lease.expires_at };
}

/** Save bytes as a file of a name, as a download the browser asks where to put. */
function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  // Kept a while after the click, which some browsers read from after it returns.
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

type Status = FilesApi.components["schemas"]["FileStatus"];

/**
 * A download of a version of a file, saved under its name, and whether one is being saved or
 * wasn't.
 */
export function useDownload(place: Place, name: string | undefined) {
  const { context, tenant, workspace, artifact } = place;
  const { queries, queryClient } = context;
  const [saving, setSaving] = useState<"saving" | "failed" | null>(null);
  const download = async (version: number) => {
    setSaving("saving");
    try {
      // Tried again once, at once, not as often as a read the page makes itself: the person waits.
      const content = queries.files.content(tenant, workspace, artifact, version);
      save(await queryClient.fetchQuery({ ...content, retry: 1, retryDelay: 0 }), name ?? artifact);
      setSaving(null);
    } catch {
      setSaving("failed");
    }
  };
  return { saving, download } as const;
}

/** What a download's status region says while it goes: its failure is said where it is shown. */
export const downloadingSaid = (saving: "saving" | "failed" | null) =>
  saving === "saving" ? "Downloading…" : "";

/**
 * Who has a file, and the reader's check-out and check-in, or its editor here where its app's
 * build hands the file over; or, where its app is off in the workspace, that it is only read.
 * What came of what the reader did is said beneath, and focused.
 */
export function FileControls({
  place,
  native,
  me,
  status,
  onDownload,
  saving,
}: {
  place: Place;
  native: Native;
  me: string;
  status: Status;
  onDownload: (version: number) => Promise<void>;
  saving: "saving" | "failed" | null;
}) {
  const { context, tenant, workspace } = place;
  const { queries, config } = context;
  const enabled = useEnabled(queries, tenant, workspace);
  const holder = userOf(status.lease);
  const names = usePeople(queries, config.people, tenant, holder === undefined ? [] : [holder]);
  const [said, setSaid] = useState<Said | null>(null);
  // What came of an action is focused as it is said: the control that did it may be gone.
  const told = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (said !== null && !said.quiet) {
      told.current?.focus();
    }
  }, [said]);
  const on = status.enabled && enabled(native.integration);
  const held = holderOf(status.lease, me, names);
  // Switched off while it is edited here, the editor stays, with the work in it, and says so.
  const editing = useEditing()?.artifact === place.artifact;
  return (
    <>
      {!on && editing && (
        <Alert tone="warn">
          {native.app} was switched off in this workspace while you edited {status.name}: a save
          won't be checked in. Download your work from {native.app} before you close it.
        </Alert>
      )}
      {on || editing ? (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <FileHolder holder={held} />
            {held.kind === "agent" && (
              <span className="text-muted text-sm">
                It can be checked out once the edit is done.
              </span>
            )}
          </div>
          <CheckOut
            place={place}
            status={status}
            app={native.app}
            editor={editorAt(deploymentAt(config, location.origin).editors, native.integration)}
            onSaid={setSaid}
            onDownload={onDownload}
          />
        </>
      ) : (
        <Alert>
          {native.app} is off in this workspace: you can read and download this file, but not check
          it out, and the agent can't edit it.
        </Alert>
      )}
      {said !== null && (
        <div ref={told} tabIndex={-1} className="outline-none">
          <Alert tone={said.tone}>{said.text}</Alert>
        </div>
      )}
      {saving === "failed" && (
        <Alert tone="error">The file wasn't downloaded. Try again in a moment.</Alert>
      )}
    </>
  );
}

/**
 * What a revision changed in a native file's words, from the text the app read from it and from
 * the revision before it, compared word by word only when asked: each side is a read, and the
 * comparison can take a moment.
 */
export function TextChanges({
  queries,
  tenant,
  workspace,
  artifact,
  versions,
}: {
  queries: Queries;
  tenant: string;
  workspace: string;
  artifact: string;
  /** The revision before, and the revision. */
  versions: readonly [number, number];
}) {
  const [open, setOpen] = useState(false);
  return (
    <Disclosure
      look="link"
      summary="Changes to its words"
      open={open}
      onOpenChange={setOpen}
      className="text-sm"
    >
      {open && (
        <Compared
          queries={queries}
          tenant={tenant}
          workspace={workspace}
          artifact={artifact}
          versions={versions}
        />
      )}
    </Disclosure>
  );
}

function Compared({
  queries,
  tenant,
  workspace,
  artifact,
  versions,
}: {
  queries: Queries;
  tenant: string;
  workspace: string;
  artifact: string;
  versions: readonly [number, number];
}) {
  const [before, after] = useQueries({
    queries: versions.map((each) => queries.files.text(tenant, workspace, artifact, each)),
  });
  const [was, is] = [before?.data, after?.data];
  // Compared once for each pair of texts, not on every event the page's stream brings.
  const changed = useMemo(
    () => (typeof was === "string" && typeof is === "string" ? changes(was, is, "words") : null),
    [was, is],
  );
  if (before?.isError || after?.isError) {
    return <p className="pt-2 text-muted">Its words couldn't be read.</p>;
  }
  if (was === undefined || is === undefined) {
    return <p className="pt-2 text-muted">Reading its words…</p>;
  }
  if (was === null || is === null) {
    return <p className="pt-2 text-muted">The app read no words from one of these versions.</p>;
  }
  return <Diff changes={changed} className="pt-2" />;
}
