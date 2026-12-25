/**
 * A thread's menu: sharing it, and restricting it to the people it's shared with or lifting
 * that, each where grantr allows (portalr ADR-0022).
 */

import { type Answer, type Api, type GrantrApi, refusal } from "@portalr/client";
import { Alert, glyphs, Menu, type MenuItem, useLoaded } from "@portalr/ui";
import { type Ref, startTransition, useActionState, useId, useState } from "react";

type AuditEntry = GrantrApi.components["schemas"]["AuditEntry"];

/** How full the chat is, loaded the first time the menu opens (portalr ADR-0098). */
const loadMeter = () => import("./on-demand/chat-meter");

/** What the menu needs to say how full the chat is: where it is read, and for which model. */
export interface Fill {
  readonly api: Api;
  readonly tenant: string;
  readonly workspace: string;
  readonly thread: string;
  /** The model the next message will ask for; null is the agent's own. */
  readonly model: string | null;
  /** A turn is running: when it ends, the figure is read again. */
  readonly running: boolean;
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
        label="Thread actions"
        icon={glyphs.more}
        items={items}
        onOpenChange={setOpened}
        {...(triggerRef && { triggerRef })}
        describedBy={said}
        note={
          meter.module ? (
            <meter.module.ChatMeter
              place={fill}
              thread={fill.thread}
              model={fill.model}
              running={fill.running}
              id={said}
            />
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
