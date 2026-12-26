/**
 * What a compaction of a chat says (portalr ADR-0117; artifactr ADR-0112, ADR-0116), loaded the
 * first time one is opened: the summary's lines, each with the words it rests on and whose they
 * are, what the agent no longer reads of it, and how it was made. It is read as it is opened, as
 * the reader may see it then, with what people have changed since (artifactr ADR-0117). Of the one
 * the agent reads by, whoever may takes lines out, adds their own and undoes (ADR-0118). A model
 * wrote the lines and anyone may be quoted in them, so all of it is drawn as plain text. Why a
 * model's lines were refused may hold its error, and isn't shown. It imports nothing of the kit,
 * whose parts the chat hands it.
 */

import { ADDED_LINES, type Artifactr, type ArtifactrV1, usePeople, WAYS } from "@portalr/client";
import type { Disclosure, FailureAlert, Heading, Minute, Reading } from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { author, unnamedPeople } from "../author";
import type { Place } from "../check-out";
import {
  AddedSize,
  Adding,
  adding,
  type ChangeParts,
  type ChangesSummary,
  type Draft,
  drafted,
  edit,
  type MayChange,
  type Step,
  stepsOf,
  Undoing,
  unchanged,
} from "./summary-changes";

type Line = ArtifactrV1.SummaryLine;

/** The parts of a summary, in their order, by what a person calls them. */
const SECTIONS: readonly (readonly [Line["section"], string])[] = [
  ["goal", "What people want"],
  ["decided", "Decided"],
  ["limits", "Not to do"],
  ["open", "Not answered yet"],
  ["facts", "Exact values"],
  ["replies", "How its other replies began"],
];

/** By any name: a page that has been open for long may read what a newer server wrote. */
const WHOSE: Readonly<Record<string, string>> = {
  person: "A person",
  agent: "The agent",
  tool: "A tool",
};

/** What was open as it was made, by its kind: one, and several. */
const CARRIED: Record<ArtifactrV1.Carried["kind"], readonly [string, string]> = {
  proposal: ["proposal", "proposals"],
  approval: ["approval", "approvals"],
  question: ["question", "questions"],
  artifact: ["file it follows", "files it follows"],
};

/** What was done to make a version of another, by its `change`; "Changed" for one not known here. */
const CHANGES: Readonly<Record<string, string>> = {
  edited: "Edited",
  redone: "Written again",
  undone: "Put back",
};

const count = (tokens: number) => tokens.toLocaleString("en");

/** "2 proposals, 1 question and 3 files it follows", or null where nothing was open. */
export function carriedIn(carries: readonly ArtifactrV1.Carried[]): string | null {
  const counts = (Object.keys(CARRIED) as ArtifactrV1.Carried["kind"][]).flatMap((kind) => {
    const n = carries.filter((one) => one.kind === kind).length;
    return n === 0 ? [] : `${n} ${CARRIED[kind][n === 1 ? 0 : 1]}`;
  });
  return counts.length === 0 ? null : new Intl.ListFormat("en-GB").format(counts);
}

/** Which lines are to go, and the button that says so of one, or that it stays after all. */
interface Takes {
  readonly out: ReadonlySet<string>;
  readonly button: (id: string, words: string) => ReactNode;
}

/** A line as it is listed: what it says, and, as the summary is changed, whether it is to go. */
function Listed({
  id,
  words,
  takes,
  children,
}: {
  id: string | null | undefined;
  words: string;
  takes: Takes | undefined;
  children: ReactNode;
}) {
  const gone = id != null && takes?.out.has(id);
  return (
    <li className="flex min-w-0 items-start gap-2 text-sm">
      <span
        className={`flex min-w-0 flex-1 flex-col gap-0.5 break-words ${gone ? "text-muted line-through" : ""}`}
      >
        {children}
      </span>
      {id && takes?.button(id, words)}
    </li>
  );
}

/** Whether whoever reads the line may take it out: they read all of it, and it has an id. */
const takeable = (line: Line) =>
  Boolean(line.id) && (line.text !== "" || line.section === "replies");

/**
 * Lines of one part. One whose words the reader may not see has only its quote, and so has one no
 * model wrote; the agent's own replies need no name. The first is for someone else to take out,
 * who can read all of it (artifactr ADR-0117).
 */
function Lines({ lines, takes }: { lines: readonly Line[]; takes?: Takes | undefined }) {
  return (
    <ul className="m-0 flex flex-col gap-3 p-0">
      {lines.map((line, at) => (
        <Listed
          key={line.id || at}
          id={takeable(line) ? line.id : null}
          words={line.text || line.quote}
          takes={takes}
        >
          {line.text !== "" && <span>{line.text}</span>}
          <span className={line.text === "" ? undefined : "text-muted"}>
            {line.section !== "replies" && WHOSE[line.origin] && `${WHOSE[line.origin]}: `}“
            {line.quote}”
          </span>
        </Listed>
      ))}
    </ul>
  );
}

function Row({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 sm:flex-row sm:gap-4">
      <dt className="w-28 shrink-0 text-muted">{name}</dt>
      <dd className="m-0 min-w-0 break-words">{children}</dd>
    </div>
  );
}

export function Summary({
  context,
  me,
  tenant,
  workspace,
  thread,
  compacted,
  latest,
  onChange,
  mayStop,
  parts,
}: MayChange & {
  context: Place["context"];
  me: string;
  tenant: string;
  workspace: string;
  thread: string;
  compacted: Artifactr.Compacted;
  /** Whether it is what the agent reads by, or read by until it was undone: only that is changed. */
  latest: boolean;
  parts: ChangeParts & {
    readonly Disclosure: typeof Disclosure;
    readonly FailureAlert: typeof FailureAlert;
    readonly Heading: typeof Heading;
    readonly Minute: typeof Minute;
    readonly Reading: typeof Reading;
  };
}) {
  const { queries, config } = context;
  const read = useQuery(queries.artifactr.compaction(tenant, workspace, thread, compacted.read));
  // What the person is doing about it, which outlives a change someone else makes meanwhile.
  const [draft, setDraft] = useState<Draft | null>(null);
  const [step, setStep] = useState<Step | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // A press takes its own button away, so the focus goes to what is said in its place.
  const about = useRef<HTMLParagraphElement>(null);
  const doing = draft ? "changing" : (step?.label ?? said);
  useEffect(() => {
    if (doing !== null) {
      about.current?.focus();
    }
  }, [doing]);
  const begin = (next: { draft?: Draft; step?: Step; said?: string }) => {
    setDraft(next.draft ?? null);
    setStep(next.step ?? null);
    setSaid(next.said ?? null);
    setFailed(null);
  };
  const send = latest ? onChange : undefined;
  const actor = read.data?.actor;
  const added = read.data?.event.added ?? [];
  const names = usePeople(
    queries,
    config.people,
    tenant,
    unnamedPeople(actor ? [{ actor }, ...added.map(({ by }) => ({ actor: by }))] : [], me),
  );
  const note = said && (
    <p ref={about} tabIndex={-1} className="font-medium text-sm outline-none">
      {said}
    </p>
  );
  if (read.isError) {
    return (
      <div className="flex flex-col items-start gap-2">
        {note}
        <parts.FailureAlert lead="This couldn't be read." error={read.error} />
        <parts.Button variant="secondary" size="sm" onClick={() => void read.refetch()}>
          Try again
        </parts.Button>
      </div>
    );
  }
  if (!read.data) {
    return (
      <>
        {note}
        <parts.Reading>Reading what the agent reads…</parts.Reading>
      </>
    );
  }
  const { at, event } = read.data;
  const lines = event.lines ?? [];
  const sent = lines.filter((line) => !line.faded);
  const faded = lines.filter((line) => line.faded);
  const carried = carriedIn(event.carries ?? []);
  const left = event.left_out?.length ?? 0;
  const summarized = event.summarizes_to != null;
  const { automatic, change, how } = event;
  const by = author(read.data.actor, me, names);
  const made = (
    <dl className="m-0 flex flex-col gap-2 text-sm">
      <Row name={change == null ? "When" : (CHANGES[change] ?? "Changed")}>
        <parts.Minute at={at} />, {automatic ? "by itself" : `by ${by === "You" ? "you" : by}`}
        {automatic &&
          `, at ${count(automatic.used_tokens)} of ${count(automatic.maximum_tokens)} tokens`}
      </Row>
      <Row name="Messages">
        {change == null
          ? `About ${count(event.tokens_before)} tokens before, and about ${count(event.tokens_after)} after`
          : `About ${count(event.tokens_after)} tokens now`}
      </Row>
      <Row name="How">
        {how == null
          ? "Newest two turns whole"
          : ((WAYS as Readonly<Record<string, string>>)[how] ?? "In a way this page doesn't know")}
      </Row>
      {event.model && <Row name="Written by">{event.model}</Row>}
      {event.note && <Row name="Asked for">{event.note}</Row>}
      {carried && <Row name="Open then">{carried}</Row>}
    </dl>
  );
  const steps = send ? stepsOf(compacted) : [];
  const editable = send !== undefined && summarized && !compacted.undone;
  const controls = step && send && (
    <Undoing
      key={step.label}
      {...{ step, standing: compacted.id, mayStop, onChange: send, about, parts }}
      // Putting one back takes nobody's lines away: they come back with it.
      added={compacted.undone ? [] : added}
      read={{ context, tenant, workspace, thread }}
      onDone={(done) => begin({ said: done })}
      onCancel={() => begin({})}
    />
  );
  const offers = !draft && !step && (editable || steps.length > 0) && (
    <div className="flex flex-wrap gap-2">
      {editable && (
        <parts.Button
          variant="secondary"
          size="sm"
          onClick={() => begin({ draft: drafted(compacted.id) })}
        >
          Change the summary
        </parts.Button>
      )}
      {steps.map((each) => (
        <parts.Button
          key={each.label}
          variant="secondary"
          size="sm"
          onClick={() => begin({ step: each })}
        >
          {each.label}
        </parts.Button>
      ))}
    </div>
  );
  if (!summarized) {
    return (
      <>
        {note}
        {event.reason && (
          <p className="text-muted text-sm">
            No summary could be made this time, so only tool results are left out.
          </p>
        )}
        {made}
        {controls}
        {offers}
      </>
    );
  }
  const takes: Takes | undefined = draft
    ? {
        out: draft.out,
        button: (id, words) => (
          <parts.Button
            variant="ghost"
            size="sm"
            disabled={saving}
            onClick={() => {
              const out = new Set(draft.out);
              if (!out.delete(id)) {
                out.add(id);
              }
              setDraft({ ...draft, out });
            }}
          >
            {draft.out.has(id) ? "Keep" : "Take out"}
            <span className="sr-only"> {words}</span>
          </parts.Button>
        ),
      }
    : undefined;
  const staying = added.filter((line) => !draft?.out.has(line.id)).map((line) => line.text);
  const fits = !draft || staying.length + adding(draft).length <= ADDED_LINES.most;
  const edits = draft && fits ? edit(draft, event.compaction_id, [...sent, ...added]) : null;
  const save = async (command: ChangesSummary) => {
    setSaving(true);
    setFailed(null);
    const settled = await send?.(command);
    setSaving(false);
    if (settled?.outcome === "done") {
      begin({ said: "Saved. The agent reads it like this from its next request." });
    } else if (settled) {
      setFailed(unchanged(settled));
    }
  };
  return (
    <>
      {note}
      {draft && (
        <p ref={about} tabIndex={-1} className="text-sm outline-none">
          Take lines out, or add your own. Nothing changes until you save.
          {sent.some((line) => !takeable(line)) &&
            " A line with no button is one you can't read all of, or is from before they could be taken out."}
        </p>
      )}
      {draft && draft.of !== compacted.id && (
        <parts.Alert>
          Someone changed this just now, and it is shown as it is now. What you had begun is still
          here.
        </parts.Alert>
      )}
      {sent.length + added.length === 0 && (
        <p className="text-muted text-sm">There are no lines.</p>
      )}
      {[...SECTIONS, [null, "Other"] as const].map(([section, name]) => {
        const mine = sent.filter((line) =>
          section === null
            ? SECTIONS.every(([known]) => known !== line.section)
            : line.section === section,
        );
        return (
          mine.length > 0 && (
            <section key={name} aria-label={name} className="flex flex-col gap-2">
              <parts.Heading level={3} look="label">
                {name}
              </parts.Heading>
              <Lines lines={mine} takes={takes} />
            </section>
          )
        );
      })}
      {(added.length > 0 || draft) && (
        <section aria-label="Added by people" className="flex flex-col gap-3">
          <parts.Heading level={3} look="label">
            Added by people
          </parts.Heading>
          {added.length > 0 && (
            <ul className="m-0 flex flex-col gap-3 p-0">
              {added.map((line) => (
                <Listed key={line.id} id={line.id} words={line.text} takes={takes}>
                  <span>{line.text}</span>
                  <span className="text-muted">{author(line.by, me, names)}</span>
                </Listed>
              ))}
            </ul>
          )}
          {draft ? (
            <Adding {...{ draft, parts }} onDraft={setDraft} standing={staying} />
          ) : (
            <AddedSize texts={added.map((line) => line.text)} />
          )}
        </section>
      )}
      {draft && (
        <>
          {failed && <parts.Alert tone="error">{failed}</parts.Alert>}
          <div className="flex flex-wrap gap-2">
            <parts.Button
              size="sm"
              disabled={edits === null}
              pending={saving}
              onClick={() => edits && void save(edits)}
            >
              Save
            </parts.Button>
            <parts.Button variant="secondary" size="sm" disabled={saving} onClick={() => begin({})}>
              Cancel
            </parts.Button>
          </div>
        </>
      )}
      {event.words_from != null && (
        <p className="text-muted text-sm">
          It also reads what people wrote in the newest of those messages, word for word.
        </p>
      )}
      {event.reason && (
        <p className="text-muted text-sm">The model added no line of its own this time.</p>
      )}
      {left > 0 && (
        <p className="text-muted text-sm">
          {left === 1 ? "1 file isn't in it: it was" : `${left} files aren't in it: they were`}{" "}
          hidden from someone it was written for.
        </p>
      )}
      {controls}
      {offers}
      {faded.length > 0 && (
        <parts.Disclosure
          summary={`${faded.length} older ${faded.length === 1 ? "line" : "lines"} the agent no longer reads`}
          className="text-sm"
          panelClassName="pt-2"
        >
          <Lines lines={faded} />
        </parts.Disclosure>
      )}
      <parts.Disclosure summary="How it was made" className="text-sm" panelClassName="pt-2">
        {made}
      </parts.Disclosure>
    </>
  );
}
