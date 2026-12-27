/**
 * The menu on a chat's row (portalr ADR-0108), in the panel's list and on the Chats page: a "…"
 * button that opens what can be done with the chat, which for now is **Rename…**, offered to
 * whoever may write in it, as its own page offers it. What grantr allows is asked as the menu
 * opens, not as the list is drawn; a chat whose own page was open has the answer already. A chat
 * known to be one its reader may only read has no button; where that is learned by opening the
 * menu, the menu says it and the button stays, so that nothing closes or goes from under the reader.
 */

import { type Artifactr, allowedIn } from "@portalr/client";
import { type MenuItem, RowMenu } from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { useRouteContext } from "@tanstack/react-router";
import { type ReactNode, useRef, useState } from "react";
import { CHAT_ACTIONS, threadOf } from "./chat-access";
import { RenameChat } from "./rename-chat";
import { useStream } from "./workspace";

type Place = { readonly tenant: string; readonly workspace: string };

/** The chat the dialog is open for, as it was named when it was asked for. */
type Renaming = { readonly id: string; readonly name: string; readonly standIn: boolean };

/** Before any dialog has been asked for. */
const NONE: Renaming = { id: "", name: "", standIn: false };

/** What the menu says in place of what it would offer: nothing known yet, nothing read, or nothing. */
function unoffered(may: boolean | undefined, failed: boolean) {
  if (may === false) {
    return "You can only read this chat";
  }
  return failed ? "What you may do here couldn't be read" : "Checking…";
}

function ChatMenu({
  chat,
  tenant,
  workspace,
  onRename,
}: Place & {
  chat: Artifactr.Thread;
  /** Open the dialog for this chat; the button is where focus goes back to. */
  onRename: (chat: Artifactr.Thread, button: HTMLButtonElement | null) => void;
}) {
  const { queries } = useRouteContext({ from: "/_signed" });
  const checks = allowedIn(queries, tenant, threadOf(workspace, chat.id), CHAT_ACTIONS);
  const [open, setOpen] = useState(false);
  const [opened, setOpened] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  // Asked once the menu is opened; what an earlier ask or the chat's own page read is kept.
  const asked = useQuery({ ...checks, enabled: open });
  const may = asked.data?.has("artifactr:post_message");
  if (may === false && !opened) {
    return null;
  }
  const items: MenuItem[] = may
    ? [{ label: "Rename…", onSelect: () => onRename(chat, button.current) }]
    : [
        {
          label: unoffered(may, asked.isError),
          disabled: true,
          onSelect: () => undefined,
        },
      ];
  return (
    <RowMenu
      label={`Options for ${chat.title || "Untitled"}`}
      items={items}
      triggerRef={button}
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        setOpened(true);
      }}
    />
  );
}

/**
 * The menu of each chat in a list, and the one dialog they share, which renames the chat whose menu
 * opened it. Draw `dialog` once beside the list, and `menu(chat)` in each row.
 */
export function useChatMenus({ tenant, workspace }: Place): {
  menu: (chat: Artifactr.Thread) => ReactNode;
  dialog: ReactNode;
} {
  const stream = useStream();
  const [renaming, setRenaming] = useState<Renaming>(NONE);
  const [open, setOpen] = useState(false);
  const back = useRef<HTMLElement | null>(null);
  const onRename = (chat: Artifactr.Thread, button: HTMLButtonElement | null) => {
    back.current = button;
    setRenaming({ id: chat.id, name: chat.title, standIn: chat.standIn });
    setOpen(true);
  };
  return {
    menu: (chat) => (
      <ChatMenu chat={chat} tenant={tenant} workspace={workspace} onRename={onRename} />
    ),
    dialog: (
      <RenameChat
        open={open}
        onOpenChange={setOpen}
        name={renaming.name}
        standIn={renaming.standIn}
        onRename={(title) => stream.send({ type: "rename_thread", thread_id: renaming.id, title })}
        finalFocus={back}
      />
    ),
  };
}
