/**
 * What a compaction of a chat says (portalr ADR-0117; artifactr ADR-0112, ADR-0116), loaded the
 * first time one is opened: the summary's lines, each with the words it rests on and whose they
 * are, what the agent no longer reads of it, and how it was made. It is read as it is opened, as
 * the reader may see it then, with what people have changed since (artifactr ADR-0117). A model
 * wrote the lines and anyone may be quoted in them, so all of it is drawn as plain text. Why a
 * model's lines were refused may hold its error, and isn't shown. It imports nothing of the kit,
 * whose parts the chat hands it.
 */

import { type ArtifactrV1, usePeople, WAYS } from "@portalr/client";
import type { Button, Disclosure, FailureAlert, Heading, Minute, Reading } from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { author, unnamedPeople } from "../author";
import type { Place } from "../check-out";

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

/**
 * Lines of one part. One whose words the reader may not see has only its quote, and so has one no
 * model wrote; the agent's own replies need no name.
 */
function Lines({ lines }: { lines: readonly Line[] }) {
  return (
    <ul className="m-0 flex flex-col gap-3 p-0">
      {lines.map((line, at) => (
        <li key={at} className="flex min-w-0 flex-col gap-0.5 break-words text-sm">
          {line.text !== "" && <span>{line.text}</span>}
          <span className={line.text === "" ? undefined : "text-muted"}>
            {line.section !== "replies" && WHOSE[line.origin] && `${WHOSE[line.origin]}: `}“
            {line.quote}”
          </span>
        </li>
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
  seq,
  parts,
}: {
  context: Place["context"];
  me: string;
  tenant: string;
  workspace: string;
  thread: string;
  seq: number;
  parts: {
    readonly Button: typeof Button;
    readonly Disclosure: typeof Disclosure;
    readonly FailureAlert: typeof FailureAlert;
    readonly Heading: typeof Heading;
    readonly Minute: typeof Minute;
    readonly Reading: typeof Reading;
  };
}) {
  const { queries, config } = context;
  const read = useQuery(queries.artifactr.compaction(tenant, workspace, thread, seq));
  const actor = read.data?.actor;
  const added = read.data?.event.added ?? [];
  const names = usePeople(
    queries,
    config.people,
    tenant,
    unnamedPeople(actor ? [{ actor }, ...added.map(({ by }) => ({ actor: by }))] : [], me),
  );
  if (read.isError) {
    return (
      <div className="flex flex-col items-start gap-2">
        <parts.FailureAlert lead="This couldn't be read." error={read.error} />
        <parts.Button variant="secondary" size="sm" onClick={() => void read.refetch()}>
          Try again
        </parts.Button>
      </div>
    );
  }
  if (!read.data) {
    return <parts.Reading>Reading what the agent reads…</parts.Reading>;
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
  if (!summarized) {
    return (
      <>
        {event.reason && (
          <p className="text-muted text-sm">
            No summary could be made this time, so only tool results are left out.
          </p>
        )}
        {made}
      </>
    );
  }
  return (
    <>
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
              <Lines lines={mine} />
            </section>
          )
        );
      })}
      {added.length > 0 && (
        <section aria-label="Added by people" className="flex flex-col gap-2">
          <parts.Heading level={3} look="label">
            Added by people
          </parts.Heading>
          <ul className="m-0 flex flex-col gap-3 p-0">
            {added.map((line) => (
              <li key={line.id} className="flex min-w-0 flex-col gap-0.5 break-words text-sm">
                <span>{line.text}</span>
                <span className="text-muted">{author(line.by, me, names)}</span>
              </li>
            ))}
          </ul>
        </section>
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
