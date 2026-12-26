/**
 * What a message is sent with (portalr ADR-0106): one control at the end of the message box, the
 * same at every width, that says the model where there is a choice of one and that the agent asks
 * first where it does, and opens the choices themselves, a panel over the box and a sheet on a
 * phone: the model, whether the agent asks before it changes something, and how full the chat is.
 * It is the chat page's alone, so it loads with that page, never with the first.
 */

import { type Api, type Artifactr, fellBack, type OfferedModel } from "@portalr/client";
import {
  Button,
  ChoiceList,
  glyphs,
  Icon,
  ModeSwitch,
  Popover,
  type Sent,
  useLoaded,
} from "@portalr/ui";
import { useId, useRef, useState } from "react";
import { type ChatModel, DEFAULT } from "./chat-model";

type Mode = Artifactr.Thread["mode"];

/** How full the chat is, loaded the first time the choices open (portalr ADR-0098). */
const loadMeter = () => import("./on-demand/chat-meter");

/**
 * What is known of a model for sure, in a line, or nothing: the list the workspace offers carries
 * no description, and none is made up.
 */
export function about(model: OfferedModel): string | undefined {
  const facts = [
    model.id === DEFAULT && "the workspace's default",
    model.id === "fast" && "small and quick",
    model.reasoning && "thinks before it answers",
    model.local && "runs locally",
  ].filter(Boolean);
  const line = facts.join(", ");
  return line === "" ? undefined : `${line.charAt(0).toUpperCase()}${line.slice(1)}`;
}

export function ChatOptions({
  place,
  thread,
  models: { offered, model, choose },
  running,
  mode,
  live,
  onMode,
  onOpen,
}: {
  place: { readonly api: Api; readonly tenant: string; readonly workspace: string };
  thread: string;
  models: ChatModel;
  /** A turn is running: the next message joins it, and keeps its model. */
  running: boolean;
  mode: Mode;
  /** Whether what is changed here can be sent: the connection is up. */
  live: boolean;
  /** Set whether the agent asks first, where the reader may; none leaves it said, not set. */
  onMode: ((mode: Mode) => Sent) | undefined;
  /** The choices opened: a pointer that opens them may give nothing the focus, which reads the models. */
  onOpen: () => void;
}) {
  const [open, setOpen] = useState(false);
  const meter = useLoaded(loadMeter, open);
  const size = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const choice = offered.length > 1;
  const current = choice ? offered.find((each) => each.id === (model ?? DEFAULT)) : undefined;
  const asks = mode === "suggest";
  return (
    <Popover
      label="Chat options"
      align="end"
      // Over the whole box, so that what is written stays in view.
      anchor={() => (trigger.current as HTMLButtonElement).form}
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) {
          onOpen();
        }
      }}
      className="w-80 max-w-full gap-4"
      trigger={
        <Button ref={trigger} variant="ghost" size="sm" className="min-w-0 gap-1.5 px-2">
          <span className="sr-only">Chat options{(current || asks) && ": "}</span>
          {/* On a phone the words have the room: the model is said, and in the sheet. */}
          {current && <span className="max-w-40 truncate phone:sr-only">{current.label}</span>}
          {current && asks && <span className="sr-only">, </span>}
          {/* Said where it is so, since it changes what comes of a message. */}
          {asks && <span className="font-normal text-muted">Asks first</span>}
          <Icon icon={glyphs.slidersHorizontal} className="size-(--icon-button-icon)" />
        </Button>
      }
    >
      {choice && (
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
      <ModeSwitch mode={mode} disabled={!live} onChange={onMode} />
      <section aria-labelledby={`${size}-name`} className="flex flex-col gap-1">
        <span id={`${size}-name`} className="font-semibold text-muted text-sm">
          Chat size
        </span>
        {meter.module ? (
          <meter.module.ChatMeter
            place={place}
            thread={thread}
            model={model}
            running={running}
            id={size}
          />
        ) : (
          <p className="text-muted text-xs">
            {meter.failed ? "It couldn't be read." : "Reading it…"}
          </p>
        )}
      </section>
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
