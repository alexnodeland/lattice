/**
 * Where a chat was compacted, as a line of its log (portalr ADR-0117): what its agent has read
 * since in place of what came before, which a press opens. Nothing is taken from the chat. The
 * words say no more than the log does there: the newest turns stay whole, so what is summarized
 * is older than the messages just above.
 */

import {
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
  useLoaded,
} from "@portalr/ui";
import { type ComponentProps, useState } from "react";
import type { Entry } from "./thread-log";

const loadSummary = () => import("./on-demand/summary");

type Summary = Awaited<ReturnType<typeof loadSummary>>["Summary"];

/** The kit's parts the summary draws with: imported there, they would be a chunk every page names. */
const PARTS = { Button, Disclosure, FailureAlert, Heading, Minute, Reading };

export function CompactedLine({
  compacted: { read, summarized, latest },
  ...place
}: {
  compacted: Extract<Entry, { kind: "compacted" }>;
} & Omit<ComponentProps<Summary>, "seq" | "parts">) {
  const [open, setOpen] = useState(false);
  const { module: summary, failed, error } = useLoaded(loadSummary, open);
  return (
    <li className="flex items-center gap-2 before:flex-1 before:border-line before:border-t after:flex-1 after:border-line after:border-t">
      <Button
        variant="ghost"
        size="sm"
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
        className="shrink whitespace-normal font-normal text-muted text-xs"
      >
        {summarized
          ? "Older messages are summarized for the agent"
          : "Older tool results are left out for the agent"}
        <Icon icon={glyphs.chevronRight} className="size-3 shrink-0 rtl:-scale-x-100" />
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title={summarized ? "Summary for the agent" : "Left out for the agent"}
        description={
          latest
            ? summarized
              ? "The agent reads this in place of the older messages. They are all still in the chat."
              : "The agent reads the messages as they are, without the older tool results. They are all still in the chat."
            : "The chat was compacted again after this, and the agent reads by that one now."
        }
      >
        {failed ? (
          <div className="flex flex-col items-start gap-2">
            <FailureAlert error={error} />
            <Button variant="secondary" size="sm" onClick={() => retry(loadSummary)}>
              Try again
            </Button>
          </div>
        ) : (
          summary && <summary.Summary {...place} seq={read} parts={PARTS} />
        )}
      </Dialog>
    </li>
  );
}
