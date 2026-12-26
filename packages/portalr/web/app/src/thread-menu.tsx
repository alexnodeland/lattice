/**
 * A thread's menu: sharing it, and restricting it to the people it's shared with or lifting
 * that, each where grantr allows (portalr ADR-0022).
 */

import { type Answer, type GrantrApi, type OfferedModel, refusal } from "@portalr/client";
import { Alert, glyphs, Menu, type MenuItem, useLoaded } from "@portalr/ui";
import { type Ref, startTransition, useActionState, useId, useState } from "react";
import type { SizeRead } from "./chat-standing";

type AuditEntry = GrantrApi.components["schemas"]["AuditEntry"];

/** How full the chat is, loaded the first time the menu opens (portalr ADR-0098). */
const loadMeter = () => import("./on-demand/chat-size");

/** What the menu needs to say how full the chat is, which the page holds (portalr ADR-0107). */
export interface Fill {
  readonly size: SizeRead;
  /** The models there are, to name the one it is for. */
  readonly offered: readonly OfferedModel[];
  /** The menu opened: the size is read, if nothing read it yet. */
  readonly onOpen: () => void;
}

export function ThreadMenu({
  restricted,
  onRestrict,
  onShare,
  triggerRef,
  fill,
}: {
  /** Whether it's restricted, or null for no Restrict item: whoever may not read that. */
  restricted: boolean | null;
  /** Restrict it, or lift its restriction: the opposite of `restricted`. */
  onRestrict: () => Promise<Answer<AuditEntry>>;
  /** Open its sharing, or null for no Share item. */
  onShare: (() => void) | null;
  /** The menu's button, which focus returns to from its sharing. */
  triggerRef?: Ref<HTMLButtonElement>;
  /** How full the chat is, said in the menu. */
  fill: Fill;
}) {
  const [opened, setOpened] = useState(false);
  const meter = useLoaded(loadMeter, opened);
  const said = useId();
  const [refused, restrict, restricting] = useActionState(async () => {
    const answer = await onRestrict();
    return answer.outcome === "done" ? null : refusal("That wasn't done", answer);
  }, null);
  const items: MenuItem[] = [
    ...(onShare ? [{ label: "Share…", onSelect: onShare }] : []),
    ...(restricted === null
      ? []
      : [
          {
            label: restricted ? "Lift restriction" : "Restrict",
            onSelect: () => startTransition(restrict),
            disabled: restricting,
          },
        ]),
  ];
  if (items.length === 0) {
    return null;
  }
  return (
    <div className="flex flex-col items-end gap-1">
      <Menu
        label="Chat actions"
        icon={glyphs.more}
        items={items}
        onOpenChange={(open) => {
          setOpened(open);
          if (open) {
            fill.onOpen();
          }
        }}
        {...(triggerRef && { triggerRef })}
        describedBy={said}
        note={
          meter.module ? (
            <meter.module.ChatMeter size={fill.size} offered={fill.offered} id={said} />
          ) : (
            <p id={said} className="text-fg text-xs">
              {meter.failed
                ? "How full this chat is couldn't be read."
                : "Checking how full this chat is…"}
            </p>
          )
        }
      />
      {refused && <Alert tone="error">{refused}</Alert>}
    </div>
  );
}
