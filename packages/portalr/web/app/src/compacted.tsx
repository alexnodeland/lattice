/**
 * Where a chat was compacted, as a line of its log (portalr ADR-0117): what its agent has read
 * since in place of what came before, which a press opens, and whoever may changes or undoes
 * (ADR-0118). Nothing is taken from the chat. The words say no more than the log does there: the
 * newest turns stay whole, so what is summarized is older than the messages just above.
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

/** What the line says, what its dialog is called, and what that says it is. */
function words({ summarized, undone, latest }: Compacted): readonly [string, string, string] {
  if (undone) {
    return [
      "A compaction was undone here",
      "Compaction undone",
      summarized
        ? "The agent reads as it did before this again. This is the summary it had."
        : "The agent reads as it did before this again, with the tool results it had left out.",
    ];
  }
  const since = "The chat was compacted again after this, and the agent reads by that one now.";
  return summarized
    ? [
        "Older messages are summarized for the agent",
        "Summary for the agent",
        latest
          ? "The agent reads this in place of the older messages. They are all still in the chat."
          : since,
      ]
    : [
        "Older tool results are left out for the agent",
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
        variant="ghost"
        size="sm"
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
        className="shrink whitespace-normal font-normal text-muted text-xs"
      >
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
