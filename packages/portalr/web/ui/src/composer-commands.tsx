/**
 * The commands a message box takes (portalr ADR-0116): a slash first, a name, and what may follow.
 * Only a name it knows makes a command of what is written. Anything else that starts with a slash,
 * a path as much as a slip of the finger, is a message, and is sent as one.
 */

import { cn } from "./cn";
import { popover } from "./menu";

/** What came of a command: `kept` leaves the words in the box, and `said` is told beneath them. */
export interface Ran {
  readonly kept?: boolean;
  readonly said?: string;
}

/** A command, as its box lists and runs it. */
export interface ComposerCommand {
  /** What is written after the slash. */
  readonly name: string;
  /** What may follow the name, such as "a note": said beside it, and once the name is finished. */
  readonly takes?: string;
  /** What it does, in a few words. */
  readonly line: string;
  /** Do it, with what follows the name; none where the reader may not, which it then says. */
  readonly run: ((rest: string) => Promise<Ran>) | undefined;
}

/** The command that what is written is, with what follows its name, or null for a message. */
export function commandIn(
  text: string,
  commands: readonly ComposerCommand[],
): { readonly command: ComposerCommand; readonly rest: string } | null {
  const [, name, rest = ""] = /^\/([a-z]+)(?:\s+([\s\S]*))?$/i.exec(text.trim()) ?? [];
  const command = commands.find((each) => each.name === name?.toLowerCase());
  return command ? { command, rest: rest.trim() } : null;
}

/** The commands to offer while a name is being written: those it begins, and none once it ends. */
export function begunBy(
  text: string,
  commands: readonly ComposerCommand[],
): readonly ComposerCommand[] {
  const [, begun] = /^\/([a-z]*)$/i.exec(text) ?? [];
  return begun === undefined
    ? []
    : commands.filter(({ name, run }) => run && name.startsWith(begun.toLowerCase()));
}

/**
 * The commands over the box, as a list its words choose from: the focus stays in the words, which
 * name the one chosen (`aria-activedescendant`).
 */
export function CommandList({
  id,
  commands,
  chosen,
  onPress,
}: {
  id: string;
  commands: readonly ComposerCommand[];
  /** Which is chosen, or none. */
  chosen: number;
  /** One was pressed, by a finger, a pointer or a screen reader. */
  onPress: (command: ComposerCommand) => void;
}) {
  return (
    <div
      id={id}
      role="listbox"
      aria-label="Commands"
      className={cn(popover, "absolute inset-x-0 bottom-full z-30 mb-2 p-(--popover-pad)")}
    >
      {commands.map((command, at) => (
        <div
          key={command.name}
          id={`${id}-${command.name}`}
          role="option"
          tabIndex={-1}
          aria-selected={at === chosen}
          // The words keep the focus as a pointer presses, and with it a phone its keyboard.
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => onPress(command)}
          onKeyDown={(event) => event.key === "Enter" && onPress(command)}
          className="flex cursor-default flex-wrap items-baseline gap-x-3 rounded-(--popover-item-radius) px-(--popover-item-pad-x) py-(--popover-item-pad-y) hover:bg-wash aria-selected:bg-wash forced-colors:aria-selected:outline"
        >
          <span className="font-medium">
            /{command.name}
            {command.takes && <span className="font-normal text-muted"> [{command.takes}]</span>}
          </span>
          <span className="text-muted">{command.line}</span>
        </div>
      ))}
    </div>
  );
}
