/**
 * Where a chat was compacted, as a line of its log (portalr ADR-0117): what its agent has read
 * since in place of what came before, which a press opens, and whoever may changes or undoes
 * (ADR-0118). It says about how much it saved, where it saved any. Nothing is taken from the chat.
 */

import {
  Alert,
  Button,
  Dialog,
  Disclosure,
  FailureAlert,
  glyphs,
  Heading,
  Icon,
  Minute,
  Reading,
  retry,
  TextArea,
  useLoaded,
} from "@portalr/ui";
import { type ComponentProps, useState } from "react";
import type { Entry } from "./thread-log";

const loadSummary = () => import("./on-demand/summary");

type Summary = Awaited<ReturnType<typeof loadSummary>>["Summary"];
type Compacted = Extract<Entry, { kind: "compacted" }>;

/** The kit's parts the summary draws with: imported there, they would be a chunk every page names. */
const PARTS = { Alert, Button, Disclosure, FailureAlert, Heading, Minute, Reading, TextArea };

/** An estimate, said to two figures: 17,342 is "about 17,000". */
const ABOUT = new Intl.NumberFormat("en", { maximumSignificantDigits: 2 });

/** What the line says, what its dialog is called, and what that says it is. */
function words({
  summarized,
  undone,
  latest,
  saved,
}: Compacted): readonly [string, string, string] {
  if (undone) {
    return [
      "Compaction undone here",
      "Compaction undone",
      summarized
        ? "The agent reads as it did before this again. This is the summary it had."
        : "The agent reads as it did before this again, with the tool results it had left out.",
    ];
  }
  const here =
    saved > 0 ? `Compacted here, about ${ABOUT.format(saved)} tokens saved` : "Compacted here";
  const since = "The chat was compacted again after this, and the agent reads by that one now.";
  return summarized
    ? [
        here,
        "Summary for the agent",
        latest
          ? "The agent reads this in place of the older messages. They are all still in the chat."
          : since,
      ]
    : [
        here,
        "Left out for the agent",
        latest
          ? "The agent reads the messages as they are, without the older tool results. They are all still in the chat."
          : since,
      ];
}

export function CompactedLine({
  compacted,
  ...place
}: { compacted: Compacted } & Omit<ComponentProps<Summary>, "compacted" | "latest" | "parts">) {
  const [open, setOpen] = useState(false);
  const { module: summary, failed, error } = useLoaded(loadSummary, open);
  const [line, title, description] = words(compacted);
  return (
    <li className="flex items-center gap-2 before:flex-1 before:border-line before:border-t after:flex-1 after:border-line after:border-t">
      <Button
        variant="secondary"
        size="sm"
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
        className="shrink whitespace-normal text-xs"
      >
        <Icon icon={glyphs.compress} className="size-3.5 shrink-0 text-muted" />
        {line}
        <Icon icon={glyphs.chevronRight} className="size-3 shrink-0 rtl:-scale-x-100" />
      </Button>
      <Dialog open={open} onOpenChange={setOpen} title={title} description={description}>
        {failed ? (
          <div className="flex flex-col items-start gap-2">
            <FailureAlert error={error} />
            <Button variant="secondary" size="sm" onClick={() => retry(loadSummary)}>
              Try again
            </Button>
          </div>
        ) : (
          summary && (
            <summary.Summary
              {...place}
              compacted={compacted}
              latest={compacted.latest}
              parts={PARTS}
            />
          )
        )}
      </Dialog>
    </li>
  );
}
