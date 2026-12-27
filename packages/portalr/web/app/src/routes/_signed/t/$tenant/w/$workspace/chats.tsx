import { useMe } from "@portalr/client";
import {
  Ago,
  Button,
  ButtonLink,
  EmptyState,
  glyphs,
  Icon,
  PageHeader,
  plainTitle,
  Row,
  RowLink,
  Rows,
  RunStatus,
  SegmentedFilter,
  TextField,
} from "@portalr/ui";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useActionState, useState } from "react";
import { author } from "../../../../../../author";
import { useChatMenus } from "../../../../../../chat-menu";
import { SearchField } from "../../../../../../search";
import { markSeen } from "../../../../../../seen";
import { shownIn } from "../../../../../../shown";
import { goingOn, newChat, useChats, useMoved } from "../../../../../../side";
import { newThreadId, useToThread } from "../../../../../../start";
import { Connection, useStream, useWorkspace } from "../../../../../../workspace";

type Shown = "all" | "needs" | "working";

/**
 * Every chat in the workspace, the most recently active first (portalr ADR-0105), with who spoke
 * last and what they said, which tells two of one title apart. The URL carries the filter
 * (`show`), so a view is kept on reload and can be shared; finding one by its title is the
 * search's.
 */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/chats")({
  head: ({ params, match }) => ({
    meta: [{ title: match.context.title(`Chats · ${params.workspace}`) }],
  }),
  component: Chats,
  validateSearch: shownIn,
});

function Chats() {
  const params = Route.useParams();
  const { tenant, workspace } = params;
  const { queries, user } = Route.useRouteContext();
  const me = useMe(queries, user, tenant);
  const stream = useStream();
  const snapshot = useWorkspace();
  const navigate = useNavigate();
  const { show = "all" } = Route.useSearch();
  const going = goingOn(snapshot.state);
  const hasMoved = useMoved(params);
  const { menu, dialog } = useChatMenus(params);
  const toThread = useToThread(tenant, workspace);
  const [naming, setNaming] = useState(false);
  const [refused, start, pending] = useActionState(
    async (_last: string | null, form: FormData): Promise<string | null> => {
      const thread = newThreadId();
      const title = String(form.get("title"));
      const settled = await stream.send({ type: "create_thread", thread_id: thread, title });
      if (settled.outcome !== "done") {
        return settled.outcome === "refused"
          ? "The chat wasn't started: the server refused it."
          : "The chat wasn't started: the connection closed.";
      }
      await toThread(thread);
      return null;
    },
    null,
  );
  const live = snapshot.status === "live";
  const all = useChats();
  const needs = all.filter((chat) => going.get(chat.id) === "waiting");
  const working = all.filter((chat) => going.get(chat.id) === "working");
  const listed = show === "needs" ? needs : show === "working" ? working : all;
  const moved = all.filter(hasMoved);
  return (
    // A collection at most 1200 pixels wide, centred: rows wider than that only part the words
    // from their status (portalr ADR-0087).
    <div className="mx-auto flex w-full max-w-300 flex-col gap-6 lg:gap-8">
      <PageHeader
        title="Chats"
        actions={
          <>
            <Button
              variant="ghost"
              disabled={!live}
              aria-expanded={naming}
              className="phone:hidden"
              onClick={() => setNaming((was) => !was)}
            >
              Name one first…
            </Button>
            <ButtonLink render={newChat(params)}>
              <Icon icon={glyphs.compose} />
              New chat
            </ButtonLink>
          </>
        }
      />
      {naming && (
        <form className="flex flex-wrap items-end gap-2" action={start}>
          <TextField label="New chat's name" name="title" error={refused} required autoFocus />
          <Button type="submit" disabled={!live} pending={pending}>
            Start
          </Button>
        </form>
      )}
      <SearchField />
      {all.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <SegmentedFilter<Shown>
            label="Show"
            value={show}
            onValueChange={(chosen) =>
              void navigate({
                to: ".",
                search: chosen === "all" ? {} : { show: chosen },
                replace: true,
              })
            }
            segments={[
              { value: "all", label: "All", count: all.length },
              { value: "needs", label: "Needs you", count: needs.length },
              { value: "working", label: "Working", count: working.length },
            ]}
          />
          {moved.length > 0 && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                for (const chat of moved) {
                  markSeen(tenant, workspace, chat.id, chat.active);
                }
              }}
            >
              Mark all as read
            </Button>
          )}
        </div>
      )}
      <Connection snapshot={snapshot} onReconnect={stream.connectNow} waiting="the workspace" />
      {live && all.length === 0 && (
        <EmptyState title="No chats yet">Write to the agent on Home to start one.</EmptyState>
      )}
      {live && all.length > 0 && listed.length === 0 && (
        <EmptyState title="No chat here">None of the chats is in that state.</EmptyState>
      )}
      {listed.length > 0 && (
        <Rows label="Chats">
          {listed.map((chat) => {
            const last = chat.messages.at(-1);
            const status = going.get(chat.id);
            const said = last && `${author(last.actor, me)}: ${plainTitle(last.content) ?? "…"}`;
            const news = hasMoved(chat);
            return (
              <Row
                key={chat.id}
                name={
                  <RowLink
                    // Described by what was said last, not by a time that moves.
                    {...(said && { "aria-describedby": `${chat.id}-said` })}
                    render={
                      <Link
                        to="/t/$tenant/w/$workspace/threads/$thread"
                        params={{ ...params, thread: chat.id }}
                      />
                    }
                  >
                    {chat.title || "Untitled"}
                    {news && <span className="sr-only">, changed since you read it</span>}
                  </RowLink>
                }
                meta={
                  (said || chat.activeAt) && (
                    <span className="flex min-w-0 gap-1.5">
                      {said && (
                        <span
                          id={`${chat.id}-said`}
                          className={news ? "truncate font-medium text-fg" : "truncate"}
                        >
                          {said}
                        </span>
                      )}
                      {chat.activeAt && (
                        <span className="shrink-0 whitespace-nowrap">
                          <Ago at={chat.activeAt} />
                        </span>
                      )}
                    </span>
                  )
                }
                corner={menu(chat)}
                end={status && <RunStatus status={status === "waiting" ? "paused" : "running"} />}
              />
            );
          })}
        </Rows>
      )}
      {dialog}
    </div>
  );
}
