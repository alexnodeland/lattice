/**
 * What renaming a chat asks (portalr ADR-0108; artifactr's `rename_thread`), loaded the first time
 * the menu's Rename is chosen: a field with the chat's name in it, Save, and why the name wasn't
 * saved. Whoever may write in the chat may rename it, and the name shows at once everywhere the
 * chat is, from the log. It imports nothing of the kit, whose parts the dialog hands it: they
 * would be a chunk every page names.
 */

import type { Button, Sent, TextField } from "@portalr/ui";
import { type FormEvent, useState } from "react";
import { oneLine, TITLE_MAX } from "../chat-title";

/** Why a name wasn't saved, by how the command ended. */
export const unsaved = ({ outcome }: Awaited<Sent>) =>
  outcome === "closed"
    ? "That wasn't saved: the connection closed."
    : "That wasn't saved: the server refused it.";

export function RenameForm({
  name,
  onRename,
  onDone,
  parts,
}: {
  /** The chat's name now: what the field holds first. */
  name: string;
  /** Give the chat the name, as one line. */
  onRename: (title: string) => Sent;
  /** The name is saved, or is the one it has: the dialog closes. */
  onDone: () => void;
  parts: { readonly Button: typeof Button; readonly TextField: typeof TextField };
}) {
  const [written, setWritten] = useState(name);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const title = oneLine(written);
  const save = async (event: FormEvent) => {
    event.preventDefault();
    // A name it has already is nothing to save.
    if (title === name) {
      onDone();
      return;
    }
    setPending(true);
    const settled = await onRename(title);
    setPending(false);
    if (settled.outcome === "done") {
      onDone();
    } else {
      setError(unsaved(settled));
    }
  };
  return (
    <form className="flex flex-col gap-3" onSubmit={(event) => void save(event)}>
      <parts.TextField
        label="Name"
        name="title"
        value={written}
        maxLength={TITLE_MAX}
        error={error}
        autoFocus
        onFocus={(event) => event.currentTarget.select()}
        onChange={(event) => {
          setWritten(event.currentTarget.value);
          setError(null);
        }}
      />
      <div className="flex justify-end">
        <parts.Button type="submit" pending={pending} disabled={title === ""}>
          Save
        </parts.Button>
      </div>
    </form>
  );
}
