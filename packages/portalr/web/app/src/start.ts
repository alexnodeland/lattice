/**
 * Start a chat by writing to the agent (portalr ADR-0080): its title is the first line, its first
 * message what was written, and the page moves to it on success alone.
 */

import { useNavigate } from "@tanstack/react-router";
import { useRef } from "react";
import { TITLE_MAX } from "./chat-title";
import { alreadyMade, messageId } from "./posting";
import { useStream } from "./workspace";

export const newThreadId = () => `thr_${crypto.randomUUID().replaceAll("-", "")}`;

/** A chat's title from what starts it: the first line, cut where a title would be too long. */
const firstLine = (content: string) => {
  const line = content.trim().split("\n", 1)[0]?.trim() ?? "";
  return line.length > TITLE_MAX ? `${line.slice(0, TITLE_MAX - 1).trimEnd()}…` : line;
};

/** Go to a chat's page. */
export function useToThread(tenant: string, workspace: string) {
  const navigate = useNavigate();
  return (thread: string) =>
    navigate({
      to: "/t/$tenant/w/$workspace/threads/$thread",
      params: { tenant, workspace, thread },
    });
}

/**
 * What the composer sends to start a chat. The ids are fixed per draft, so the words, kept in the
 * composer on any failure, sent again make nothing twice: a chat already made is gone on from, a
 * message already posted is done.
 */
export function useStart(tenant: string, workspace: string) {
  const stream = useStream();
  const toThread = useToThread(tenant, workspace);
  const attempt = useRef<{
    content: string;
    thread: string;
    message: string;
    creating: string;
    posting: string;
  } | null>(null);
  return async (content: string) => {
    const ids =
      attempt.current?.content === content
        ? attempt.current
        : {
            content,
            thread: newThreadId(),
            message: messageId(),
            // The commands' own ids too: a command the server did and didn't report is the same
            // command when it is sent again.
            creating: crypto.randomUUID(),
            posting: crypto.randomUUID(),
          };
    attempt.current = ids;
    const created = await stream.send(
      {
        type: "create_thread",
        thread_id: ids.thread,
        title: firstLine(content),
        // The first line only stands in: a small model names the chat from what was written,
        // beside the first answer (artifactr ADR-0123).
        stand_in: true,
      },
      ids.creating,
    );
    if (created.outcome !== "done" && !alreadyMade(created, "thread", ids.thread)) {
      if (created.outcome === "refused") {
        // An answer: the server remembers a refusal by its command's id, so the same words,
        // sent again, need a new one to be asked.
        ids.creating = crypto.randomUUID();
      }
      return created;
    }
    const posted = await stream.send(
      {
        type: "post_message",
        thread_id: ids.thread,
        message_id: ids.message,
        content,
      },
      ids.posting,
    );
    if (posted.outcome !== "done" && !alreadyMade(posted, "message", ids.message)) {
      if (posted.outcome === "refused") {
        ids.posting = crypto.randomUUID();
      }
      return posted;
    }
    attempt.current = null;
    await toThread(ids.thread);
    return { outcome: "done" as const };
  };
}
