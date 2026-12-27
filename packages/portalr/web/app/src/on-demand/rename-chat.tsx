/**
 * What renaming a chat asks (portalr ADR-0108; artifactr's `rename_thread`), loaded the first time
 * the menu's Rename is chosen: a field with the chat's name in it, and why the name wasn't saved.
 * The dialog's own row has Save, which sends this form by its id. Whoever may write in the chat may
 * rename it, and the name shows at once everywhere the chat is, from the log. It imports nothing of
 * the kit, whose parts the dialog hands it: they would be a chunk every page names.
 */

import type { Sent, TextField } from "@portalr/ui";
import { type FormEvent, useState } from "react";
import { oneLine, TITLE_MAX } from "../chat-title";

/** Why a name wasn't saved, by how the command ended. */
export const unsaved = ({ outcome }: Awaited<Sent>) =>
  outcome === "closed"
    ? "That wasn't saved: the connection closed."
    : "That wasn't saved: the server refused it.";

export function RenameForm({
  id,
  name,
  standIn,
  onRename,
  onDone,
  onPending,
  parts,
}: {
  /** What Save names it by. */
  id: string;
  /** The chat's name now: what the field holds first. */
  name: string;
  /** Whether the name only stands in for one: then it is sent as it is, and the chat is named. */
  standIn: boolean;
  /** Give the chat the name, as one line. */
  onRename: (title: string) => Sent;
  /** The name is saved, or is the one it has: the dialog closes. */
  onDone: () => void;
  /** Whether the name is being saved: Save shows it, and sends nothing again meanwhile. */
  onPending: (pending: boolean) => void;
  parts: { readonly TextField: typeof TextField };
}) {
  const [written, setWritten] = useState(name);
  const [error, setError] = useState<string | null>(null);
  const title = oneLine(written);
  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (title === "") {
      setError("Give the chat a name.");
      return;
    }
    // A name it has already is nothing to save, unless it only stands in: it is then the person's
    // choice, which the application's own naming must not replace.
    if (title === name && !standIn) {
      onDone();
      return;
    }
    onPending(true);
    const settled = await onRename(title);
    onPending(false);
    if (settled.outcome === "done") {
      onDone();
    } else {
      setError(unsaved(settled));
    }
  };
  return (
    <form id={id} onSubmit={(event) => void save(event)}>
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
    </form>
  );
}
