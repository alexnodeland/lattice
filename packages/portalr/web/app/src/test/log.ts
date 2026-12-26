/** A workspace's log, written an event at a time, for the tests of the pages that list it. */

export const ALICE = { kind: "user", id: "alice" };
export const agent = (run: string) => ({ kind: "agent", id: "agent", run_id: run });

/** An event of the workspace's log, alice's unless told, and not a recent one. */
export const at = (
  seq: number,
  event: Record<string, unknown>,
  actor: unknown = ALICE,
  ts = "2026-10-20T00:00:00Z",
) => ({ type: "event", seq, id: `evt_${seq}`, ts, workspace_id: "notes", actor, event });

export const chat = (seq: number, id: string, title: string) =>
  at(seq, { type: "thread_created", thread_id: id, title });

/** A turn that starts in a chat, and goes on. */
export const started = (seq: number, run: string, thread: string) =>
  at(seq, { type: "run_started", run_id: run, thread_id: thread }, agent(run));

/** A turn that waits on someone, for a question's answer or for an approval, per request. */
export const paused = (
  seq: number,
  run: string,
  thread: string,
  kinds: readonly ("question" | "approval")[],
) =>
  at(
    seq,
    {
      type: "run_paused",
      run_id: run,
      thread_id: thread,
      requests: kinds.map((kind, n) => ({
        kind,
        tool_call_id: `${run}_${n}`,
        tool_name: kind === "question" ? "ask_user" : "run_script",
        args:
          kind === "question"
            ? {
                questions: [
                  {
                    question: "When?",
                    header: "When",
                    options: [{ label: "Now" }, { label: "Later" }],
                  },
                ],
              }
            : {},
      })),
    },
    agent(run),
  );

/** An edit proposed to a note, and what became of it. */
export const proposed = (seq: number, id: string, artifact = "art_note") =>
  at(seq, {
    type: "proposal_created",
    proposal_id: id,
    rationale: null,
    change: {
      type: "edit_artifact",
      artifact_id: artifact,
      base_version: 1,
      summary: `Change ${id}`,
      patch: { kind: "json_patch", ops: [{ op: "replace", path: "/text", value: "# Lisbon" }] },
    },
  });
export const rejected = (seq: number, id: string) =>
  at(seq, {
    type: "proposal_resolved",
    proposal_id: id,
    artifact_id: "art_note",
    decision: "reject",
  });

export const FLAGS = "/grantr/v1/tenants/acme/workspaces/notes/enabled-integrations";
/** A server that allows everything and has one note, for pages that read little more than the log. */
export const serve = async (request: Request, path: string) => {
  if (path === "/grantr/v1/checks") {
    return Response.json(((await request.json()) as unknown[]).map(() => true));
  }
  if (path === FLAGS) {
    return Response.json({});
  }
  if (path.endsWith("/workspaces/notes/artifacts")) {
    return Response.json([
      { id: "art_note", kind: "note", version: 1, data: { text: "# Flights on Monday" } },
    ]);
  }
  return path.startsWith("/grantr/v1/tenants/acme/") ? Response.json([]) : undefined;
};
