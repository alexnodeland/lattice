/**
 * The top of a chat (portalr ADR-0108): its title, which opens the menu of what may be done with
 * it, whether it is restricted, and at the row's end its sharing and its latest file. Sharing it,
 * and restricting it to the people it's shared with, are each offered where grantr allows them
 * (portalr ADR-0022).
 */

import { type Artifactr, changedAccess, type GrantrApi, refusal, usePeople } from "@portalr/client";
import {
  Alert,
  BarTitle,
  glyphs,
  Icon,
  IconButton,
  type MenuItem,
  PageBar,
  type Sent,
  usePhone,
} from "@portalr/ui";
import { Link, useRouteContext } from "@tanstack/react-router";
import { type RefObject, startTransition, useActionState, useRef, useState } from "react";
import { manages, useAccess } from "./chat-access";
import { RenameChat } from "./rename-chat";
import { ShareDialog } from "./share-dialog";

type Grant = GrantrApi.components["schemas"]["Grant"];

/** The people a chat may be shared with, less those who hold a role on it already. */
function shareable(
  granted: readonly Grant[] | null,
  members: readonly GrantrApi.components["schemas"]["Member"][] | null,
  held: readonly Grant[] | null,
) {
  const holding = new Set(
    (held ?? []).flatMap((grant) => (grant.to.kind === "user" ? [grant.to.id] : [])),
  );
  // Those with a role in the workspace, and, for whoever may list them, the tenant's members.
  return [
    ...new Set([
      ...(granted ?? []).flatMap((grant) =>
        grant.on.kind === "workspace" && grant.to.kind === "user" ? [grant.to.id] : [],
      ),
      ...(members ?? []).flatMap((member) => (member.kind === "user" ? [member.id] : [])),
    ]),
  ]
    .filter((person) => !holding.has(person))
    .sort();
}

export function ChatTop({
  tenant,
  workspace,
  thread,
  title,
  id,
  allowed,
  file,
  pane,
  rename,
  search,
}: {
  tenant: string;
  workspace: string;
  thread: string;
  title: string;
  /** The heading's id, for the region it names. */
  id: string;
  /** What grantr allows the reader on the chat. */
  allowed: ReadonlySet<string>;
  /** The chat's latest file, if it has one. */
  file: Artifactr.Artifact | undefined;
  /** The pane beside the chat, where the window has room for it: its button is in the row. */
  pane:
    | { open: boolean; onToggle: () => void; ref: RefObject<HTMLButtonElement | null> }
    | undefined;
  /**
   * Give the chat another name, where the reader may write in it (artifactr's `rename_thread`),
   * and the name it has: `title` says "Untitled" where it has none, and the field mustn't.
   */
  rename:
    | { readonly name: string; readonly standIn: boolean; readonly send: (title: string) => Sent }
    | undefined;
  /** Open the search of what was said in the chat, where the reader may read its history. */
  search: (() => void) | undefined;
}) {
  const { commands, queryClient, queries, config } = useRouteContext({ from: "/_signed" });
  const phone = usePhone();
  const access = useAccess(queries, tenant, workspace, manages(allowed));
  const menu = useRef<HTMLButtonElement>(null);
  const share = useRef<HTMLButtonElement>(null);
  // Its sharing opens from the menu and from the row's end: the focus goes back to which it was.
  const opener = useRef<HTMLButtonElement>(null);
  const [sharing, setSharing] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const shareFrom = (button: RefObject<HTMLButtonElement | null>) => () => {
    opener.current = button.current;
    setSharing(true);
  };
  const on = { kind: "thread", workspace, id: thread } as const;
  const held =
    access.grants?.filter((grant) => grant.on.kind === "thread" && grant.on.id === thread) ?? null;
  const people = shareable(access.grants, access.members, held);
  const names = usePeople(queries, config.people, tenant, [
    ...people,
    ...(held ?? []).flatMap((grant) => (grant.to.kind === "user" ? [grant.to.id] : [])),
  ]);
  /** A change to access, done or not, after which grantr's answers in the tenant are read again. */
  const changed = <A,>(answer: Promise<A>) => changedAccess(queryClient, tenant, answer);
  const canShare = access.ready && allowed.has("grantr:grant");
  // Whether it's restricted, or null for whoever may not say or read it.
  const restricted =
    access.ready && allowed.has("grantr:restrict") && access.restrictions !== null
      ? access.restrictions.some((item) => item.kind === "thread" && item.id === thread)
      : null;
  const [refused, restrict, restricting] = useActionState(async () => {
    const answer = await changed(commands.grantr.restrict(tenant, { on, restricted: !restricted }));
    return answer.outcome === "done" ? null : refusal("That wasn't done", answer);
  }, null);
  const items: MenuItem[] = [
    ...(search ? [{ label: "Search this chat", onSelect: search }] : []),
    ...(rename ? [{ label: "Rename…", onSelect: () => setRenaming(true) }] : []),
    ...(canShare ? [{ label: "Share…", onSelect: shareFrom(menu) }] : []),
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
  const wrong = access.failed ? "Who has access to it couldn't be read." : refused;
  return (
    <>
      <PageBar
        end={
          <>
            {/* A phone has it in the title's menu alone. */}
            {canShare && !phone && (
              <IconButton
                ref={share}
                label="Share"
                icon={glyphs.userPlus}
                onClick={shareFrom(share)}
              />
            )}
            {file && pane && (
              <IconButton
                ref={pane.ref}
                label="File beside the chat"
                icon={glyphs.fileText}
                aria-pressed={pane.open}
                onClick={pane.onToggle}
              />
            )}
            {file && !pane && (
              <IconButton
                label="Latest file"
                icon={glyphs.fileText}
                render={
                  <Link
                    to="/t/$tenant/w/$workspace/artifacts/$artifact"
                    params={{ tenant, workspace, artifact: file.id }}
                  />
                }
              />
            )}
          </>
        }
      >
        {restricted && (
          <span title="Restricted" className="ps-2">
            <Icon icon={glyphs.lock} className="text-muted" />
            <span className="sr-only">Restricted to the people it's shared with</span>
          </span>
        )}
        <BarTitle title={title} id={id} items={items} triggerRef={menu} />
      </PageBar>
      {rename && (
        <RenameChat
          open={renaming}
          onOpenChange={setRenaming}
          name={rename.name}
          standIn={rename.standIn}
          onRename={rename.send}
          finalFocus={menu}
        />
      )}
      {wrong && (
        <div className="mx-auto w-full max-w-190">
          <Alert tone="error">{wrong}</Alert>
        </div>
      )}
      {canShare && (
        <ShareDialog
          open={sharing}
          onOpenChange={setSharing}
          grants={held}
          people={people}
          names={names}
          canRevoke={allowed.has("grantr:revoke")}
          finalFocus={opener}
          onGrant={(person, role) =>
            changed(commands.grantr.grant(tenant, { role, on, to: { kind: "user", id: person } }))
          }
          onRevoke={(grant) =>
            changed(
              commands.grantr.revoke(tenant, { role: grant.role, on: grant.on, to: grant.to }),
            )
          }
        />
      )}
    </>
  );
}
