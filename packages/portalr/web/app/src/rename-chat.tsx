/**
 * The dialog a chat's menu opens to rename it (portalr ADR-0108): the chat's name in a field, Save,
 * and Cancel. Its form is loaded the first time it is opened, so the first page's bytes hold only
 * this shell.
 */

import { Button, Dialog, FailureAlert, retry, type Sent, TextField, useLoaded } from "@portalr/ui";
import { type RefObject, useId, useState } from "react";

const loadForm = () => import("./on-demand/rename-chat");

/** The kit's parts the form draws with: imported there, they would be a chunk every page names. */
const PARTS = { TextField };

export function RenameChat({
  open,
  onOpenChange,
  name,
  standIn,
  onRename,
  finalFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The chat's name now. */
  name: string;
  /**
   * Whether the name only stands in for one (artifactr ADR-0123): saving it as it is then still
   * names the chat, so that the small model that may be asking meanwhile never replaces it.
   */
  standIn: boolean;
  /** Give the chat a name. */
  onRename: (title: string) => Sent;
  /** Where focus goes when it closes: the menu it was opened from. */
  finalFocus?: RefObject<HTMLElement | null>;
}) {
  const { module: form, failed, error } = useLoaded(loadForm, open);
  const id = useId();
  const [pending, setPending] = useState(false);
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Rename the chat"
      close="Cancel"
      action={
        form && (
          <Button type="submit" form={id} aria-busy={pending} pending={pending}>
            Save
          </Button>
        )
      }
      {...(finalFocus && { finalFocus })}
    >
      {failed ? (
        <div className="flex flex-col items-start gap-2">
          <FailureAlert error={error} />
          <Button variant="secondary" size="sm" onClick={() => retry(loadForm)}>
            Try again
          </Button>
        </div>
      ) : (
        form && (
          <form.RenameForm
            name={name}
            standIn={standIn}
            onRename={onRename}
            onDone={() => onOpenChange(false)}
            id={id}
            onPending={setPending}
            parts={PARTS}
          />
        )
      )}
    </Dialog>
  );
}
