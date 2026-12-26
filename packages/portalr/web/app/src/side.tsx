/**
 * What a workspace's frame holds (portalr ADR-0105): its places, with what waits for the reader
 * counted on Inbox, the chats at hand in the panel, and a phone's places along the foot.
 */

import type { Artifactr } from "@portalr/client";
import {
  type Glyph,
  glyphs,
  IconButton,
  NavLink,
  PlaceTab,
  PlaceTabs,
  SideItem,
  SideList,
  SideNav,
} from "@portalr/ui";
import { Link, useMatchRoute } from "@tanstack/react-router";
import { useMemo, useSyncExternalStore } from "react";
import { useChatMenus } from "./chat-menu";
import { readSeen, subscribeToSeen } from "./seen";
import { useWorkspace } from "./workspace";

/** How many chats the panel holds; the rest are a link away. */
const AT_HAND = 30;

type Place = { readonly tenant: string; readonly workspace: string };

/** Each chat whose agent works, or waits on someone. */
export const goingOn = (state: Artifactr.Workspace) =>
  new Map(
    Object.values(state.runs)
      .filter((run) => run.status === "running" || run.status === "paused")
      .map((run) => [run.threadId, run.status === "paused" ? "waiting" : "working"] as const),
  );

/** How many things wait for the reader: what paused turns ask, and the open proposals. */
export const waitingIn = (state: Artifactr.Workspace) =>
  Object.values(state.runs)
    .filter((run) => run.status === "paused" && state.threads[run.threadId] !== undefined)
    .reduce((count, run) => count + run.requests.length, 0) +
  Object.values(state.proposals).filter((proposal) => proposal.status === "open").length;

/** The chats, the most recently active first. */
export const useChats = () => {
  const { threads } = useWorkspace().state;
  return useMemo(() => Object.values(threads).sort((a, b) => b.active - a.active), [threads]);
};

/** The chats this browser has read that have moved on since; one never opened here is not known. */
export function useMoved({ tenant, workspace }: Place) {
  const seen = useSyncExternalStore(subscribeToSeen, () => readSeen(tenant, workspace));
  return (thread: Artifactr.Thread) =>
    seen[thread.id] !== undefined && thread.active > (seen[thread.id] ?? 0);
}

/** A link that starts a chat: Home, with the focus in its words. It is never the page shown. */
export const newChat = (params: Place) => (
  <Link
    to="/t/$tenant/w/$workspace"
    params={params}
    hash="new"
    activeOptions={{ exact: true, includeHash: true }}
  />
);

/** The way to start a chat, by its icon. */
export const NewChat = (params: Place) => (
  <IconButton label="New chat" icon={glyphs.compose} render={newChat(params)} />
);

/**
 * What waits for the reader, where no place shows it: the way to the Inbox, with how many, while
 * the panel is folded away; nothing where none wait.
 */
export function Waiting(params: Place) {
  const waiting = waitingIn(useWorkspace().state);
  return (
    waiting > 0 && (
      <IconButton
        label="Inbox"
        icon={glyphs.inbox}
        count={waiting}
        render={<Link to="/t/$tenant/w/$workspace/inbox" params={params} />}
      />
    )
  );
}

/** A phone's way out of a chat, to all of them, with how many things wait for the reader there. */
export function AllChats(params: Place) {
  return (
    <IconButton
      label="All chats"
      icon={glyphs.chevronLeft}
      count={waitingIn(useWorkspace().state)}
      render={<Link to="/t/$tenant/w/$workspace/chats" params={params} />}
    />
  );
}

/** A phone's way out of a file's page, to all the files. */
export const AllFiles = (params: Place) => (
  <IconButton
    label="All files"
    icon={glyphs.chevronLeft}
    render={<Link to="/t/$tenant/w/$workspace/artifacts" params={params} />}
  />
);

const PLACES: readonly {
  readonly to:
    | "/t/$tenant/w/$workspace"
    | "/t/$tenant/w/$workspace/chats"
    | "/t/$tenant/w/$workspace/inbox"
    | "/t/$tenant/w/$workspace/artifacts"
    | "/t/$tenant/w/$workspace/rules";
  readonly label: string;
  readonly icon: Glyph;
}[] = [
  { to: "/t/$tenant/w/$workspace", label: "Home", icon: glyphs.house },
  { to: "/t/$tenant/w/$workspace/chats", label: "Chats", icon: glyphs.messageSquare },
  { to: "/t/$tenant/w/$workspace/inbox", label: "Inbox", icon: glyphs.inbox },
  { to: "/t/$tenant/w/$workspace/artifacts", label: "Files", icon: glyphs.files },
  { to: "/t/$tenant/w/$workspace/rules", label: "Automations", icon: glyphs.zap },
];

/** The workspace's places: in the panel, whose chats are a list of their own, or on a phone. */
export function Places({ phone = false, ...params }: Place & { phone?: boolean }) {
  const waiting = waitingIn(useWorkspace().state);
  const onRuns = useMatchRoute()({ to: "/t/$tenant/w/$workspace/runs", params });
  const [Nav, Each] = phone ? [PlaceTabs, PlaceTab] : [SideNav, NavLink];
  return (
    <Nav label="Places">
      {PLACES.filter(({ label }) => phone || label !== "Chats").map(({ to, label, icon }) => (
        <Each
          key={label}
          icon={icon}
          {...(label === "Inbox" && { count: waiting })}
          render={
            <Link
              to={to}
              params={params}
              activeOptions={{ exact: label === "Home", includeHash: false, includeSearch: false }}
              // The runs are the automations' for now, so they are the place marked there.
              {...(label === "Automations" && onRuns && { "aria-current": "true" })}
            />
          }
        >
          {label}
        </Each>
      ))}
    </Nav>
  );
}

/** The chats at hand, by name: those that wait or work marked, those that moved on heavier. */
export function ChatsAtHand(params: Place) {
  const going = goingOn(useWorkspace().state);
  const chats = useChats();
  const moved = useMoved(params);
  const { menu, dialog } = useChatMenus(params);
  return (
    <>
      <SideList label="Chats" action={<NewChat {...params} />}>
        {chats.slice(0, AT_HAND).map((chat) => (
          <SideItem
            key={chat.id}
            moved={moved(chat)}
            mark={going.get(chat.id)}
            menu={menu(chat)}
            render={
              <Link
                to="/t/$tenant/w/$workspace/threads/$thread"
                params={{ ...params, thread: chat.id }}
              />
            }
          >
            {chat.title || "Untitled"}
          </SideItem>
        ))}
        {chats.length > 0 && (
          <SideItem rest render={<Link to="/t/$tenant/w/$workspace/chats" params={params} />}>
            All chats
          </SideItem>
        )}
      </SideList>
      {dialog}
    </>
  );
}
