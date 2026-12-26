/**
 * What a message is sent with (portalr ADR-0106): one control at the end of the message box, the
 * same at every width, that says the model where there is a choice of one and that the agent asks
 * first where it does, and opens the choices themselves, a panel over the box and a sheet on a
 * phone: the model, whether the agent asks before it changes something, and the chat's size, with
 * its limits a step further (portalr ADR-0107). A ring in it fills as the chat nears its limits.
 * It is the chat page's alone, so it loads with that page, never with the first.
 */

import { type Artifactr, fellBack, type OfferedModel } from "@portalr/client";
import {
  Button,
  ChoiceList,
  Disclosure,
  glyphs,
  Icon,
  IconButton,
  ModeSwitch,
  Popover,
  type Sent,
  Switch,
  TextField,
  useLoaded,
} from "@portalr/ui";
import { type KeyboardEvent, useEffect, useRef } from "react";
import { type ChatModel, DEFAULT } from "./chat-model";
import { type Compacting, type SizeRead, type Standing, standing } from "./chat-standing";
import type { SetsLimit } from "./on-demand/chat-size";

type Mode = Artifactr.Thread["mode"];

/** What the panel shows: all its choices, the chat's size alone, or the chat's limits. */
export type Showing = "options" | "size" | "limits";

/** The chat's size and its limits, loaded the first time anything shows them (portalr ADR-0098). */
export const loadSize = () => import("./on-demand/chat-size");

/** The kit's parts the size's chunk draws with: imported there, they would be one every page names. */
const PARTS = {
  Button,
  ChoiceList,
  Disclosure,
  IconButton,
  Switch,
  TextField,
  back: glyphs.chevronLeft,
};

/** How much of its maximum a chat uses, as a ring that fills: a picture of the words beside it. */
function Ring({ fraction, tight }: Pick<Standing, "fraction" | "tight">) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className="size-4 -rotate-90">
      <circle cx="8" cy="8" r="6" className="fill-none stroke-2 stroke-line" />
      <circle
        cx="8"
        cy="8"
        r="6"
        pathLength={100}
        strokeDasharray={`${Math.min(1, fraction ?? 0) * 100} 100`}
        className={`fill-none stroke-2 ${tight ? "stroke-bad" : "stroke-good"}`}
      />
    </svg>
  );
}

/**
 * What is known of a model for sure, or nothing: the list the workspace offers carries no
 * description, and none is made up. How much it reads at once is its own; a chat may be given less.
 */
export function about(model: OfferedModel): string | undefined {
  const facts = [
    model.id === DEFAULT && "the workspace's default",
    model.id === "fast" && "small and quick",
    model.reasoning && "thinks before it answers",
    model.local && "runs locally",
  ].filter(Boolean);
  const line = facts.join(", ");
  const said = [
    line && `${line.charAt(0).toUpperCase()}${line.slice(1)}.`,
    model.window && `Reads up to ${model.window.toLocaleString("en")} tokens.`,
  ].filter(Boolean);
  return said.length > 0 ? said.join(" ") : undefined;
}

export function ChatOptions({
  models: { offered, model, choose },
  running,
  mode,
  live,
  size: held,
  compacting,
  onMode,
  onCompact,
  onLimit,
  showing,
  onShow,
}: {
  models: ChatModel;
  /** A turn is running: the next message joins it, and keeps its model. */
  running: boolean;
  mode: Mode;
  /** Whether what is changed here can be sent: the connection is up. */
  live: boolean;
  /** The chat's size, read as the box first has the focus. */
  size: SizeRead;
  compacting: Compacting | null;
  /** Compact the chat now, where the reader may: how it stands is said over the box. */
  onCompact: (() => void) | undefined;
  /** Change one of the chat's limits, where the reader may. */
  onLimit: ((command: SetsLimit) => Sent) | undefined;
  /** Set whether the agent asks first, where the reader may; none leaves it said, not set. */
  onMode: ((mode: Mode) => Sent) | undefined;
  /** What is open, if anything: the page's to say, as a command opens it too (portalr ADR-0116). */
  showing: Showing | null;
  onShow: (showing: Showing | null) => void;
}) {
  const size = useLoaded(loadSize, showing !== null).module;
  // The limits, in the options' place; the focus comes back to where they were opened from.
  const limiting = showing === "limits";
  const panel = useRef<HTMLDivElement>(null);
  const left = useRef(false);
  const back = () => {
    left.current = true;
    onShow("options");
  };
  useEffect(() => {
    if (left.current && !limiting) {
      left.current = false;
      panel.current?.querySelector<HTMLElement>("[data-limits]")?.focus();
    }
  }, [limiting]);
  // Escape in the limits goes back to the options first; in the options it closes them.
  const backOnEscape = (event: KeyboardEvent) => {
    if (event.key === "Escape" && limiting) {
      event.preventDefault();
      event.stopPropagation();
      back();
    }
  };
  const trigger = useRef<HTMLButtonElement>(null);
  const choice = offered.length > 1;
  const current = choice ? offered.find((each) => each.id === (model ?? DEFAULT)) : undefined;
  const asks = mode === "suggest";
  const { read } = held;
  const stands = read && standing(read);
  return (
    <Popover
      label="Chat options"
      align="end"
      // Over the whole box, so that what is written stays in view.
      anchor={() => (trigger.current as HTMLButtonElement).form}
      open={showing !== null}
      onOpenChange={(next) => onShow(next ? "options" : null)}
      done={limiting ? "Cancel" : "Done"}
      className="w-88 max-w-full gap-4"
      trigger={
        <Button ref={trigger} variant="ghost" size="sm" className="min-w-0 gap-1.5 px-2">
          <span className="sr-only">Chat options{(current || asks || stands?.near) && ": "}</span>
          {/* On a phone the words have the room: the model is said, and in the sheet. */}
          {current && <span className="max-w-40 truncate phone:sr-only">{current.label}</span>}
          {/* Said where it is so, since it changes what comes of a message. */}
          {asks && <span className="font-normal text-muted">Asks first</span>}
          {stands?.near && (
            <>
              <span className="sr-only">{stands.tight ? "nearly full" : "soon compacted"}</span>
              <Ring {...stands} />
            </>
          )}
          <Icon icon={glyphs.slidersHorizontal} className="size-(--icon-button-icon)" />
        </Button>
      }
    >
      <div ref={panel} onKeyDownCapture={backOnEscape} className="flex flex-col gap-4">
        {limiting && size && read?.limits && onLimit ? (
          <size.ChatLimits
            limits={read.limits}
            name={current?.label}
            onSet={onLimit}
            onBack={back}
            parts={PARTS}
          />
        ) : (
          <>
            {choice && showing !== "size" && (
              <ChoiceList
                showLabel
                label="Model"
                value={model ?? DEFAULT}
                options={offered.map((each) => ({
                  value: each.id,
                  label: each.label,
                  line: about(each),
                }))}
                disabled={running}
                hint={running ? "The turn that is running keeps its model." : undefined}
                onChange={choose}
              />
            )}
            {showing !== "size" && <ModeSwitch mode={mode} disabled={!live} onChange={onMode} />}
            {size ? (
              <size.ChatSize
                size={held}
                offered={offered}
                compacting={compacting}
                onCompact={
                  onCompact &&
                  (() => {
                    onShow(null);
                    onCompact();
                  })
                }
                onLimits={onLimit && (() => onShow("limits"))}
                parts={PARTS}
              />
            ) : (
              <p className="text-muted text-xs">Chat size</p>
            )}
          </>
        )}
      </div>
    </Popover>
  );
}

/**
 * Says, quietly, that a turn answered with another model than its message asked for, where it
 * did: the runner's notice in the thread says why. The answer is the model the provider named,
 * once it has.
 */
export function AnsweredBy({
  offered,
  run,
}: {
  offered: readonly OfferedModel[];
  run: Artifactr.Run;
}) {
  const asked = fellBack(run);
  if (asked === null) {
    return null;
  }
  const label = offered.find((model) => model.id === asked)?.label ?? asked;
  return (
    <p className="text-muted text-xs">
      {label} wasn't used: answered by {run.live.usage?.model ?? "the default model"}
    </p>
  );
}
