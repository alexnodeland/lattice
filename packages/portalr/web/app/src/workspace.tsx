/**
 * A workspace's streams, open while the workspace's routes are: artifactr's, whose store holds
 * its threads, messages, artifacts, proposals and turns, and reflexr's, whose store holds its
 * rules and runs. The routes under it read either store, and where its connection is; and what
 * either log says changed, once live, makes stale the reads it changed (`client`'s `stale`), as
 * does a command artifactr refuses as `not_enabled`, which makes the workspace's integrations
 * stale. Those integrations say what the parts inside may do: which add-ons Markdown may draw
 * (portalr ADR-0045), and whether forms and dashboards may be sent and drawn (portalr ADR-0047).
 */

import {
  type Artifactr,
  type ArtifactrStream,
  artifactr,
  type createQueries,
  type Reflexr,
  type ReflexrStream,
  reflexr,
  type Signed,
  type Snapshot,
  Stream,
  type Surfaces,
  stale,
  streamUrl,
  useEnabled,
} from "@portalr/client";
import {
  Alert,
  Button,
  failureLogged,
  forgetWords,
  IntegrationsContext,
  Reading,
} from "@portalr/ui";
import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";
import { PostingStore } from "./posting-store";

interface Streams {
  readonly artifactr: ArtifactrStream;
  readonly reflexr: ReflexrStream;
  /** The messages being posted to the workspace's chats, which outlive their pages. */
  readonly posting: PostingStore;
}

const Current = createContext<Streams | null>(null);

/**
 * Open the workspace's streams for what is inside, and close them when they go. Each connects
 * again with each refreshed token, and closes when the session ends.
 */
export function WorkspaceStreams({
  surfaces,
  signed,
  tenant,
  workspace,
  children,
}: {
  /** The libraries' surfaces, from `config.json`, which may be paths on this origin. */
  surfaces: Surfaces;
  signed: Signed;
  tenant: string;
  workspace: string;
  children: ReactNode;
}) {
  const [streams] = useState<Streams>(() => {
    const url = (surface: string) => () =>
      streamUrl(new URL(surface, location.origin).href, workspace, signed.streamSession(tenant));
    return {
      artifactr: new Stream(artifactr, {
        url: url(surfaces.artifactr),
        renew: () => signed.renew(),
      }),
      reflexr: new Stream(reflexr, { url: url(surfaces.reflexr), renew: () => signed.renew() }),
      posting: new PostingStore((thread, words) => forgetWords(`${tenant}/`, thread, words)),
    };
  });
  const queryClient = useQueryClient();
  useEffect(() => {
    const invalidate = (keys: readonly (readonly unknown[])[]) => {
      for (const queryKey of keys) {
        void queryClient.invalidateQueries({ queryKey });
      }
    };
    const unhear = [
      streams.artifactr.onLiveEvent((envelope) =>
        invalidate(stale.artifactr(tenant, workspace, envelope)),
      ),
      streams.reflexr.onLiveEvent((envelope) =>
        invalidate(stale.reflexr(tenant, workspace, envelope)),
      ),
      streams.artifactr.onRefused((result) => invalidate(stale.refusal(tenant, workspace, result))),
    ];
    return () => {
      for (const stop of unhear) {
        stop();
      }
    };
  }, [streams, queryClient, tenant, workspace]);
  useEffect(() => streams.posting.attach(streams.artifactr), [streams]);
  useEffect(() => {
    const each = [streams.artifactr, streams.reflexr];
    for (const stream of each) {
      stream.open();
    }
    const unwatch = signed.watch((change) => {
      if (change !== "refreshed") {
        // First: closing the streams settles what waits, and nothing of it may outlive the session.
        streams.posting.end();
      }
      for (const stream of each) {
        change === "refreshed" ? stream.reconnect() : stream.close();
      }
    });
    return () => {
      unwatch();
      for (const stream of each) {
        stream.close();
      }
    };
  }, [streams, signed]);
  return <Current value={streams}>{children}</Current>;
}

/**
 * The workspace's integrations, for the parts inside, which ask them by key: Markdown's add-ons,
 * and whether a form may be sent. Each is its default until they are read, and where they can't
 * be, so Mermaid and mini apps stay off.
 */
export function WorkspaceAddons({
  queries,
  tenant,
  workspace,
  children,
}: {
  queries: ReturnType<typeof createQueries>;
  tenant: string;
  workspace: string;
  children: ReactNode;
}) {
  const enabled = useEnabled(queries, tenant, workspace);
  return <IntegrationsContext value={enabled}>{children}</IntegrationsContext>;
}

function useStreams(): Streams {
  const streams = useContext(Current);
  if (streams === null) {
    throw new Error("a workspace's streams are for routes inside a workspace");
  }
  return streams;
}

/** artifactr's stream, to send commands on. */
export function useStream(): ArtifactrStream {
  return useStreams().artifactr;
}

/** The messages being posted to the workspace's chats. */
export function usePostingStore(): PostingStore {
  return useStreams().posting;
}

/** reflexr's stream, to send commands on. */
export function useAutomationStream(): ReflexrStream {
  return useStreams().reflexr;
}

/** The workspace as artifactr's log has built it so far, and the connection, as they change. */
export function useWorkspace(): Snapshot<Artifactr.Workspace> {
  const stream = useStream();
  return useSyncExternalStore(stream.subscribe, stream.snapshot);
}

/** The workspace's rules and runs as reflexr's log has built them, and the connection. */
export function useAutomation(): Snapshot<Reflexr.Workspace> {
  const stream = useAutomationStream();
  return useSyncExternalStore(stream.subscribe, stream.snapshot);
}

/**
 * What a workspace's area shows before a log has been read, or once its connection has ended:
 * nothing when it is live.
 */
export function Connection({
  snapshot,
  waiting,
  onReconnect,
}: {
  snapshot: Snapshot<unknown>;
  /** What is being read, such as "the workspace". */
  waiting: string;
  /** Connect again now, offered once the connection has ended (portalr ADR-0080). */
  onReconnect?: () => void;
}) {
  // The server's own words of why, if it said, go to the console alone (portalr ADR-0070).
  useEffect(() => {
    if (snapshot.status === "closed" && snapshot.error) {
      failureLogged(snapshot.error);
    }
  }, [snapshot.status, snapshot.error]);
  // Access may be given back with the page open: when it becomes visible, or the network
  // returns, it connects once more. No timer: a refusal shows the same alert again.
  const noAccess = snapshot.status === "closed" && snapshot.noAccess === true;
  useEffect(() => {
    if (!noAccess || !onReconnect) {
      return;
    }
    const again = () => {
      if (document.visibilityState !== "hidden") {
        onReconnect();
      }
    };
    document.addEventListener("visibilitychange", again);
    window.addEventListener("online", again);
    return () => {
      document.removeEventListener("visibilitychange", again);
      window.removeEventListener("online", again);
    };
  }, [noAccess, onReconnect]);
  const offline = useSyncExternalStore(subscribeToOnline, () => !navigator.onLine);
  const reconnecting = snapshot.status === "connecting" && snapshot.seq > 0;
  const longer = useAfter(reconnecting, RECONNECT_NOTICE);
  if (noAccess) {
    return (
      <Alert tone="error">
        <span className="flex flex-wrap items-center gap-x-3 gap-y-2">
          You don't have access to this workspace.
          {onReconnect ? (
            <Button variant="secondary" size="sm" onClick={onReconnect}>
              Check again
            </Button>
          ) : null}
        </span>
      </Alert>
    );
  }
  if (snapshot.status === "closed") {
    return (
      <Alert tone="error">
        <span className="flex flex-wrap items-center gap-x-3 gap-y-2">
          {onReconnect ? (
            <>
              {offline ? "You're offline." : "The connection to this workspace ended."}
              <Button variant="secondary" size="sm" onClick={onReconnect}>
                Connect now
              </Button>
            </>
          ) : (
            "The connection to this workspace ended. Reload the page to connect again."
          )}
        </span>
      </Alert>
    );
  }
  // Connecting again after the log was read: what is shown stays, and what is sent waits for it.
  if (reconnecting) {
    if (!longer) {
      return null; // a token's renewal, or a blink: nothing to tell yet
    }
    return (
      <p role="status" className="text-muted text-sm">
        {offline ? "You're offline. " : "Connecting again… "}What you send goes once it is
        connected.
      </p>
    );
  }
  if (snapshot.status !== "live") {
    return <Reading>Reading {waiting}…</Reading>;
  }
  return null;
}

/** How long a connection that is made again goes unmentioned, in milliseconds. */
const RECONNECT_NOTICE = 1500;

/** Whether `active` has been true for `ms` milliseconds without a break. */
function useAfter(active: boolean, ms: number): boolean {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!active) {
      setLate(false);
      return;
    }
    const timer = setTimeout(() => setLate(true), ms);
    return () => clearTimeout(timer);
  }, [active, ms]);
  return active && late;
}

/** The browser's word on whether it is online, heard as it changes. */
function subscribeToOnline(onChange: () => void) {
  window.addEventListener("online", onChange);
  window.addEventListener("offline", onChange);
  return () => {
    window.removeEventListener("online", onChange);
    window.removeEventListener("offline", onChange);
  };
}
