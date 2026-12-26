/**
 * How a person changes what a chat's agent reads (portalr ADR-0118; artifactr ADR-0117): the lines
 * they take out and add, saved as one change, and an undo of the last step, asked about first. It
 * is part of the summary's own chunk, and imports nothing of the kit, whose parts it is handed.
 */

import { ADDED_LINES, type Artifactr, type ArtifactrV1, addedTokens } from "@portalr/client";
import type { Alert, Button, Sent, TextArea } from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { type RefObject, useState } from "react";
import type { Place } from "../check-out";

/** A command that changes what the agent reads, as the stream sends it, but for its thread. */
export type ChangesSummary =
  | Omit<ArtifactrV1.EditSummary, "thread_id">
  | { readonly type: "undo_compaction"; readonly of: string; readonly to: string | null }
  | { readonly type: "set_thread_setting"; readonly key: "compact:auto"; readonly value: false };

/** What a person may do here, each only where grantr allows it. */
export interface MayChange {
  /** Send a command that changes what the agent reads. */
  readonly onChange?: ((command: ChangesSummary) => Sent) | undefined;
  /** Whether they may also stop the chat from compacting by itself. */
  readonly mayStop: boolean;
}

export interface ChangeParts {
  readonly Alert: typeof Alert;
  readonly Button: typeof Button;
  readonly TextArea: typeof TextArea;
}

/** Why the server left things as they were, by the `reason` of its refusal (artifactr ADR-0117). */
const WHY: Readonly<Record<string, string>> = {
  not_in_effect:
    "That wasn't done: someone changed this just now. It is shown here as it is now, so look at it again.",
  withheld: "That wasn't saved: you can read only part of a line you took out.",
  too_many_lines: `That wasn't saved: people may add up to ${ADDED_LINES.most} lines.`,
  no_room: "That wasn't done: this chat doesn't have room for what it would put back.",
  busy: "That wasn't done: the agent is answering. Try again once it has.",
  already: "The agent reads it like this already.",
};

/** The refusal's `reason`, where the server gave one. */
const reasonOf = ({ result }: Awaited<Sent>): string | undefined => {
  const { reason } = (result?.rejection ?? {}) as { readonly reason?: unknown };
  return typeof reason === "string" ? reason : undefined;
};

/** Why a change wasn't made, in words of the portal's own. */
export function unchanged(settled: Awaited<Sent>): string {
  if (settled.outcome === "closed") {
    return "That wasn't done: the connection closed.";
  }
  return WHY[reasonOf(settled) ?? ""] ?? "That wasn't done: the server refused it.";
}

const lines = (count: number) => (count === 1 ? "1 line" : `${count} lines`);

/** How much of each of the agent's requests people's lines take: the server's own estimate. */
export function AddedSize({ texts, limit = false }: { texts: readonly string[]; limit?: boolean }) {
  const size = `about ${addedTokens(texts).toLocaleString("en")} tokens of each request`;
  return (
    <p className="text-muted text-xs">
      {limit
        ? `${texts.length} of at most ${ADDED_LINES.most} lines${texts.length > 0 ? `, ${size}` : ""}`
        : `${size.charAt(0).toUpperCase()}${size.slice(1)}`}
    </p>
  );
}

/** What someone has changed of a summary, before they save it. */
export interface Draft {
  /** The version they began from: with another in effect by now, what they see has changed. */
  readonly of: string;
  readonly out: ReadonlySet<string>;
  readonly adds: readonly string[];
  readonly words: string;
}

export const drafted = (of: string): Draft => ({ of, out: new Set(), adds: [], words: "" });

/** A line as the server keeps it: in one line, however it was written. */
const oneLine = (words: string) => words.trim().replace(/\s+/g, " ");

/** The lines a draft adds, with the one still in the box: nobody loses it by saving. */
export const adding = ({ adds, words }: Draft) => {
  const last = oneLine(words);
  return last === "" ? adds : [...adds, last];
};

/** What an edit would send, or null where nothing is changed. What is gone by now is left out. */
export function edit(
  draft: Draft,
  of: string,
  lines: readonly { readonly id?: string | null }[],
): ChangesSummary | null {
  const takes_out = lines.flatMap(({ id }) => (id && draft.out.has(id) ? [id] : []));
  const adds = adding(draft);
  // The schema's type for the lines is a list of each length there may be, which no list here is.
  return takes_out.length + adds.length === 0
    ? null
    : {
        type: "edit_summary",
        of,
        takes_out,
        adds: adds as NonNullable<ArtifactrV1.EditSummary["adds"]>,
      };
}

/** The lines someone is about to add, and the box for one more. */
export function Adding({
  draft,
  onDraft,
  standing,
  parts,
}: {
  draft: Draft;
  onDraft: (draft: Draft) => void;
  /** The people's lines that stay, whose room these share. */
  standing: readonly string[];
  parts: ChangeParts;
}) {
  const all = [...standing, ...adding(draft)];
  const full = all.length >= ADDED_LINES.most;
  return (
    <div className="flex flex-col gap-3">
      {draft.adds.length > 0 && (
        <ul aria-label="Lines to add" className="m-0 flex flex-col gap-2 p-0">
          {draft.adds.map((text, at) => (
            <li key={at} className="flex min-w-0 items-start gap-2 text-sm">
              <span className="min-w-0 flex-1 break-words">{text}</span>
              <parts.Button
                variant="ghost"
                size="sm"
                onClick={() => onDraft({ ...draft, adds: draft.adds.filter((_, n) => n !== at) })}
              >
                Remove<span className="sr-only"> {text}</span>
              </parts.Button>
            </li>
          ))}
        </ul>
      )}
      <parts.TextArea
        label="Add a line in your own words"
        hint="Everyone in this chat sees it. The agent goes by it where the summary says otherwise."
        rows={2}
        maxLength={ADDED_LINES.longest}
        value={draft.words}
        onValueChange={(words) => onDraft({ ...draft, words: String(words) })}
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <AddedSize texts={all} limit />
        <parts.Button
          variant="secondary"
          size="sm"
          disabled={oneLine(draft.words) === "" || full}
          onClick={() => onDraft({ ...draft, adds: adding(draft), words: "" })}
        >
          Add another
        </parts.Button>
      </div>
    </div>
  );
}

/** What an undo here would do: undo the last step, or put back what an undo took away. */
export interface Step {
  /** The version it is a step back from: with another in effect by now, it isn't what was asked. */
  readonly of: string;
  /** The words on its button, and on the one that does it. */
  readonly label: string;
  readonly act: string;
  readonly to: Artifactr.Version | null;
  /** What it does, in a sentence. */
  readonly about: string;
  /** Whether people's lines may go with it: they do as a step is undone, not as one comes back. */
  readonly loses: boolean;
  /** What is said once it is done. */
  readonly done: string;
}

/** What can be undone, or put back, of the compaction that a chat's agent reads by. */
export function stepsOf(compacted: Artifactr.Compacted): readonly Step[] {
  const { id: of, undone, undo, undid, summarized } = compacted;
  const what = summarized ? "this summary in place of the older messages" : "fewer tool results";
  if (undone) {
    return undid
      ? [
          {
            ...{ of, label: "Put it back", act: "Put it back", to: undid, loses: false },
            ...{ about: `The agent will read ${what} again.`, done: "It was put back." },
          },
        ]
      : [];
  }
  const back: Step[] = undid
    ? [
        {
          ...{ of, label: "Put the change back", act: "Put it back", to: undid, loses: false },
          ...{ about: "The summary will be as it was before the undo.", done: "It was put back." },
        },
      ]
    : [];
  if (undo === null) {
    return back;
  }
  return undo.what === "change"
    ? [
        {
          ...{ of, label: "Undo the last change", act: "Undo", to: undo.to, loses: true },
          ...{ about: "The summary will be as it was before it.", done: "The change was undone." },
        },
        ...back,
      ]
    : [
        ...back,
        {
          ...{ of, label: "Undo the compaction", act: "Undo", to: undo.to, loses: true },
          about: undo.to
            ? "The agent will read by the compaction before this one again, so each request is longer."
            : "The agent will read the older messages as they were again, so each request is longer.",
          done: "The compaction was undone.",
        },
      ];
}

/** How many of people's lines an undo takes with it, as far as that is known. */
function Lost({
  added,
  to,
  read: { context, tenant, workspace, thread },
}: {
  added: readonly ArtifactrV1.AddedLine[];
  to: Artifactr.Version | null;
  read: { context: Place["context"]; tenant: string; workspace: string; thread: string };
}) {
  const before = useQuery({
    ...context.queries.artifactr.compaction(tenant, workspace, thread, to?.read ?? 0),
    enabled: to !== null && added.length > 0,
  });
  const kept = to === null ? [] : before.data && (before.data.event.added ?? []);
  if (added.length === 0) {
    return null;
  }
  if (!kept) {
    return " Lines that people added since go with it.";
  }
  const gone = added.filter((line) => kept.every(({ id }) => id !== line.id)).length;
  return gone > 0 && ` ${lines(gone)} that people added ${gone === 1 ? "goes" : "go"} with it.`;
}

/**
 * An undo, asked about before it is done. Where the chat would be compacted again at once, it says
 * so, and one press does both: it stops compacting by itself, and undoes (artifactr ADR-0117).
 */
export function Undoing({
  step,
  standing,
  added,
  read,
  mayStop,
  onChange,
  onDone,
  onCancel,
  about,
  parts,
}: {
  step: Step;
  /** The version in effect by now. */
  standing: string;
  added: readonly ArtifactrV1.AddedLine[];
  read: { context: Place["context"]; tenant: string; workspace: string; thread: string };
  mayStop: boolean;
  onChange: (command: ChangesSummary) => Sent;
  onDone: (said: string) => void;
  onCancel: () => void;
  /** Where the focus is as it opens: what it would do. */
  about: RefObject<HTMLParagraphElement | null>;
  parts: ChangeParts;
}) {
  const [doing, setDoing] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [again, setAgain] = useState(false);
  const act = async (stop: boolean) => {
    setDoing(true);
    setFailed(null);
    if (stop) {
      const stopped = await onChange({
        ...{ type: "set_thread_setting", key: "compact:auto", value: false },
      });
      if (stopped.outcome !== "done") {
        setDoing(false);
        setFailed(unchanged(stopped));
        return;
      }
    }
    const settled = await onChange({
      type: "undo_compaction",
      of: step.of,
      to: step.to?.id ?? null,
    });
    setDoing(false);
    if (settled.outcome === "done") {
      onDone(stop ? `${step.done} This chat no longer compacts by itself.` : step.done);
      return;
    }
    const compacts = reasonOf(settled) === "would_compact";
    setAgain(compacts);
    if (!compacts) {
      setFailed(
        stop ? `This chat no longer compacts by itself. ${unchanged(settled)}` : unchanged(settled),
      );
    }
  };
  // Its own command makes another version too, just before it is told that it was done.
  if (step.of !== standing && !doing) {
    return (
      <div className="flex flex-col items-start gap-3">
        <parts.Alert>
          Someone changed this just now, and it is shown as it is now. Nothing was undone.
        </parts.Alert>
        <parts.Button variant="secondary" size="sm" onClick={onCancel}>
          Look again
        </parts.Button>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <p ref={about} tabIndex={-1} className="text-sm outline-none">
        {step.about}
        {step.loses && <Lost added={added} to={step.to} read={read} />}
      </p>
      {again && (
        <parts.Alert tone="warn">
          This chat would compact again before the next answer, since it does so by itself when it
          is this full.{" "}
          {mayStop
            ? "You can stop that for this chat, and undo. It can then fill up, and says so when it does."
            : "Someone who may change this chat's limits can stop that first."}
        </parts.Alert>
      )}
      {failed && <parts.Alert tone="error">{failed}</parts.Alert>}
      <div className="flex flex-wrap gap-2">
        {again ? (
          mayStop && (
            <parts.Button size="sm" pending={doing} onClick={() => act(true)}>
              Stop compacting by itself, and undo
            </parts.Button>
          )
        ) : (
          <parts.Button size="sm" pending={doing} onClick={() => act(false)}>
            {step.act}
          </parts.Button>
        )}
        <parts.Button variant="secondary" size="sm" disabled={doing} onClick={onCancel}>
          Cancel
        </parts.Button>
      </div>
    </div>
  );
}
