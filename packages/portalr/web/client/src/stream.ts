/**
 * A store over one workspace's WebSocket stream, for artifactr's protocol or reflexr's.
 *
 * It says `hello` from the last `seq` it has applied, follows the replay to `replay_complete`, and
 * applies each event to its state through the protocol's reducer, once, in `seq` order. When the
 * connection drops it reconnects and resumes from that `seq`; when `welcome` says `reset`, it
 * discards its state and rebuilds from the replay. Commands carry a `command_id`, and those still
 * unanswered when the connection drops are sent again, with the same id, so the server carries
 * each out once. Components read it through `subscribe` and `snapshot`, as React's
 * `useSyncExternalStore` asks.
 */

/** An envelope from the log: every event frame has its `seq`. */
export interface Envelope {
  readonly type: "event";
  readonly seq: number;
}

/** What a server sends for a command: its id, and whether it was carried out. */
export interface Result {
  readonly type: "command_result";
  readonly command_id: string;
  readonly ok: boolean;
  readonly rejection?: { readonly [key: string]: unknown } | null;
}

/**
 * The most bytes of one command the server reads, as the application's default limit on a
 * WebSocket message and a request's body has it (lattice-core's `MESSAGE`). A command past it is
 * refused here, as `too_large`, and never sent: the server would close the connection for it, and
 * the command would go again, for ever, as one still unanswered.
 */
export const COMMAND_BYTES = 4 * 1024 * 1024;

/** The close code of a WebSocket whose message was past the server's limit (RFC 6455's 1009). */
const TOO_BIG = 1009;

/** The server no longer knows who is asking: the token has ended, or was turned off. */
const UNKNOWN = 4401;
/** The close code of a person who may no longer read what the stream carries. */
const NO_ACCESS = 4403;

/** A frame, as the store acts on it. */
export type Classified<Frame, R extends Result> =
  | { readonly kind: "welcome"; readonly headSeq: number; readonly reset: boolean }
  | { readonly kind: "replay_complete" }
  | { readonly kind: "event"; readonly envelope: Extract<Frame, Envelope> }
  | { readonly kind: "result"; readonly result: R }
  | {
      readonly kind: "error";
      readonly message: string;
      readonly commandId?: string | null | undefined;
    }
  | { readonly kind: "other"; readonly frame: Frame };

/**
 * A command's end.
 *
 * - `done`: it was carried out, now or by an earlier try. For `post_message`, that means the
 *   message was posted, not that its turn ran.
 * - `refused`: the server refused it, with the rejection in `result`.
 * - `closed`: the store was closed before an answer came, or the server sent an error it didn't
 *   name a command in while this one was waiting. Either way it may have been carried out; with
 *   `unsure`, the server's error, which is why it isn't known. Sent again under the same ids,
 *   it is carried out once.
 */
export type Settled<R extends Result> =
  | { readonly outcome: "done" | "refused"; readonly result: R }
  | { readonly outcome: "closed"; readonly unsure?: string };

/** One protocol's part: its name, its frames, its reducer, and which commands create by id. */
export interface Protocol<State, Frame, Command, R extends Result> {
  /** The protocol's identifier, which is also the WebSocket subprotocol: `artifactr.v1`. */
  readonly name: string;
  /** The state before any event. */
  initial(): State;
  /** What a frame is, to the store. */
  classify(frame: Frame): Classified<Frame, R>;
  /** The state after one event; the same object if the event changes nothing. */
  apply(state: State, envelope: Extract<Frame, Envelope>): State;
  /** The state after a frame that isn't an event, welcome, result or error, such as a live frame. */
  other(state: State, frame: Frame): State;
  /**
   * The state as a connection is welcomed without a reset, which keeps what the events built:
   * what the server sends again on every connection, such as a run's live frames, starts over,
   * from what the welcome says, such as the runs under way.
   */
  welcome?(state: State, frame: Frame): State;
  /** Whether the command creates something under an id the client chose. */
  creates(command: Command): boolean;
  /** The result of a command refused here, before it was sent, for the reason `reason`. */
  refusal(commandId: string, reason: "too_large"): R;
}

/** Where the store is in its connection's life. */
export type Status = "connecting" | "replaying" | "live" | "closed";

/** What a component reads. */
export interface Snapshot<State> {
  readonly state: State;
  /** The last `seq` applied: the store's position in the log. */
  readonly seq: number;
  readonly status: Status;
  /** The last `error` frame's message: a frame the server couldn't parse, or a failed command. */
  readonly error: string | null;
  /** Set once the server ended the connection because the person may no longer read (4403). */
  readonly noAccess?: boolean;
}

/** Close codes after which reconnecting by itself can't help (both protocols' 4400, 4401, 4403). */
const FINAL = new Set([4400, 4401, 4403]);

/** The most to wait before each reconnect, in milliseconds; the last repeats. Equal jitter. */
const BACKOFF = [100, 500, 1000, 2000, 5000];

/**
 * How long a connection must stay live before the next drop is a fresh start. One that is dropped
 * the moment it is caught up, as a server does for a client it finds too slow, is still failing.
 */
const STABLE = 10_000;

/**
 * The least time between two renewals of the token, in milliseconds. A server that says it no
 * longer knows who is asking, over and over, is not answered with a new token each time: after
 * one, the next 4401 within this time is final, until the person presses Connect now.
 */
export const RENEW_EVERY = 60_000;

/** The least time between two renewals when a person presses Connect now: a press connects at once. */
export const RENEW_EVERY_PRESSED = 10_000;

/** The fields a hello frame carries that the store sets itself. */
type Handshake = "type" | "protocol" | "resume_after_seq" | "from_head";

export interface StreamOptions<Hello> {
  /** The stream's URL, `ws://` or `wss://`, read at every connect, as `streamUrl` makes it. */
  readonly url: () => string;
  /** The hello's own fields, such as artifactr's `threads` or reflexr's `types`. */
  readonly hello?: Omit<Hello, Handshake>;
  /** Where to resume from: the last `seq` of a tail already read over REST. */
  readonly after?: number;
  /** Start at the log's head, replaying nothing, on the first connect; resume from there after. */
  readonly fromHead?: boolean;
  /**
   * Gets a fresh token, and says whether there is one. When the server closes the connection
   * because it no longer knows who is asking (4401), the store asks for one and, if it comes,
   * connects again from where it was, as when a session's token is refreshed; if none does, the
   * person is signed out, and the connection ends as it always did. Not twice within
   * {@link RENEW_EVERY}: a server that keeps saying 4401 ends the connection for good.
   */
  readonly renew?: () => Promise<boolean>;
}

interface Pending<Command, R extends Result> {
  readonly command: Command;
  /** The bytes of the frame it goes as. */
  readonly bytes: number;
  sent: number;
  settle(settled: Settled<R>): void;
}

/**
 * Which of the commands still unanswered the server closed the connection for, as one past its
 * message limit: the largest of those that were sent. One not sent yet is never it.
 */
export function largestSent(
  pending: Iterable<readonly [string, { readonly sent: number; readonly bytes: number }]>,
): string | undefined {
  let largest: readonly [string, number] | undefined;
  for (const [id, { sent, bytes }] of pending) {
    if (sent > 0 && (largest === undefined || bytes > largest[1])) {
      largest = [id, bytes];
    }
  }
  return largest?.[0];
}

/** A command as the frame it is sent in. */
const commandFrame = (commandId: string, command: unknown) =>
  JSON.stringify({ type: "command", command_id: commandId, command });

/** How many bytes a command's frame is. */
const frameBytes = (commandId: string, command: unknown) =>
  new TextEncoder().encode(commandFrame(commandId, command)).length;

export class Stream<State, Frame, Command, R extends Result, Hello> {
  readonly protocol: Protocol<State, Frame, Command, R>;
  readonly options: StreamOptions<Hello>;
  #current: Snapshot<State>;
  #socket: WebSocket | null = null;
  #attempt = 0;
  /** One renewal of the token is tried per connection that went live: a token the server refuses again is final. */
  #renewable = true;
  /** When the token was last renewed, for the floor under renewals; `null` before any. */
  #renewedAt: number | null = null;
  #stopped = true;
  #fromHead: boolean;
  #timer: ReturnType<typeof setTimeout> | null = null;
  #stable: ReturnType<typeof setTimeout> | null = null;
  /** A telling put off until the next frame, while one is. */
  #later: (() => void) | null = null;
  readonly #listeners = new Set<() => void>();
  readonly #live = new Set<(envelope: Extract<Frame, Envelope>) => void>();
  readonly #refused = new Set<(result: R) => void>();
  readonly #pending = new Map<string, Pending<Command, R>>();

  /** A store, closed until `open`; `state` is what a tail read over REST built, if any. */
  constructor(
    protocol: Protocol<State, Frame, Command, R>,
    options: StreamOptions<Hello>,
    state: State = protocol.initial(),
  ) {
    this.protocol = protocol;
    this.options = options;
    this.#fromHead = options.fromHead ?? false;
    this.#current = { state, seq: options.after ?? 0, status: "closed", error: null };
  }

  /** The current snapshot; a new object whenever anything in it changes. */
  readonly snapshot = (): Snapshot<State> => this.#current;

  /** Calls `listener` after every change, until the returned function is called. */
  readonly subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => this.#listeners.delete(listener);
  };

  /**
   * Calls `listener` with each event applied once the store is live, until the returned function
   * is called: what changes after the reads a screen made, not the replay that caught up to them.
   */
  readonly onLiveEvent = (listener: (envelope: Extract<Frame, Envelope>) => void): (() => void) => {
    this.#live.add(listener);
    return () => this.#live.delete(listener);
  };

  /**
   * Calls `listener` with the server's answer to each command of this store's that it refused,
   * until the returned function is called: a refusal that says something changed, such as an
   * integration turned off, can make a read stale, whichever screen sent the command.
   */
  readonly onRefused = (listener: (result: R) => void): (() => void) => {
    this.#refused.add(listener);
    return () => this.#refused.delete(listener);
  };

  /** Connects, and keeps reconnecting after drops, until `close`. */
  open(): void {
    if (this.#stopped) {
      this.#stopped = false;
      this.#connect();
    }
  }

  /**
   * Connects again now, on a new connection, whatever the store's state: after the session's token
   * is refreshed, say, or after the server refused the old one (4401). A field, as `snapshot` and
   * `subscribe` are, so a page can hand it on detached, as a button's handler.
   */
  readonly reconnect = (): void => {
    this.#stopped = false;
    this.#attempt = 0; // a fresh start: a refreshed token, or a person asking
    this.#detach();
    this.#connect();
  };

  /**
   * Connects again now, as a person asked: a new start, which may renew the token once even
   * within the minute, so that it works after the network was away, but not if the last renewal
   * is less than {@link RENEW_EVERY_PRESSED} old. For a button's handler.
   */
  readonly connectNow = (): void => {
    const since = this.#renewedAt === null ? null : Date.now() - this.#renewedAt;
    if (since === null || since < 0 || since >= RENEW_EVERY_PRESSED) {
      this.#renewedAt = null; // a press may renew, if the last renewal is not a few seconds old
    }
    this.#renewable = true;
    this.reconnect();
  };

  /** Closes the connection for good, and settles every unanswered command as `closed`. */
  close(): void {
    this.#stopped = true;
    this.#detach();
    this.#settleAll();
    this.#update({ status: "closed" });
  }

  /** Settles every unanswered command as `closed`. */
  #settleAll(): void {
    for (const pending of this.#pending.values()) {
      pending.settle({ outcome: "closed" });
    }
    this.#pending.clear();
  }

  /**
   * Sends a command, now if connected and otherwise once reconnected, and settles on its end: when
   * it is answered, or when the store is closed, which includes the server refusing it for good.
   */
  send(command: Command, commandId: string = crypto.randomUUID()): Promise<Settled<R>> {
    if (this.#stopped || this.#current.status === "closed") {
      return Promise.resolve({ outcome: "closed" });
    }
    const bytes = frameBytes(commandId, command);
    if (bytes > COMMAND_BYTES) {
      return Promise.resolve({
        outcome: "refused",
        result: this.protocol.refusal(commandId, "too_large"),
      });
    }
    return new Promise((settle) => {
      this.#pending.set(commandId, { command, bytes, sent: 0, settle });
      if (this.#current.status === "replaying" || this.#current.status === "live") {
        this.#transmit(commandId);
      }
    });
  }

  /** Forgets the current socket and any pending reconnect, so nothing from them reaches the store. */
  #detach(): void {
    for (const timer of [this.#timer, this.#stable]) {
      clearTimeout(timer ?? undefined);
    }
    this.#timer = null;
    this.#stable = null;
    this.#later?.();
    this.#later = null;
    const socket = this.#socket;
    this.#socket = null;
    socket?.close(1000);
  }

  #connect(): void {
    this.#update({ status: "connecting", noAccess: false });
    const socket = new WebSocket(this.options.url(), this.protocol.name);
    this.#socket = socket;
    socket.onopen = () => {
      const position = this.#fromHead
        ? { from_head: true }
        : { resume_after_seq: this.#current.seq };
      socket.send(
        JSON.stringify({
          ...this.options.hello,
          type: "hello",
          protocol: this.protocol.name,
          ...position,
        }),
      );
    };
    socket.onmessage = (message) => {
      if (this.#socket === socket) {
        this.#receive(JSON.parse(String(message.data)) as Frame);
      }
    };
    socket.onclose = (closed) => {
      if (this.#socket !== socket) {
        return; // a socket the store already let go of
      }
      this.#socket = null;
      clearTimeout(this.#stable ?? undefined);
      if (closed.code === TOO_BIG) {
        this.#refuseLargest();
      }
      const renew = this.options.renew;
      const since = this.#renewedAt === null ? null : Date.now() - this.#renewedAt;
      // A clock set back is a time long past, not a floor that stays shut until it catches up.
      const due = since === null || since < 0 || since >= RENEW_EVERY;
      if (closed.code === UNKNOWN && renew !== undefined && this.#renewable && due) {
        this.#renewable = false;
        this.#renewedAt = Date.now();
        this.#renewAndReconnect(renew);
        return;
      }
      if (this.#stopped || FINAL.has(closed.code)) {
        // Nothing will answer what is still unanswered: no one waits for it for ever.
        this.#settleAll();
        this.#update({ status: "closed", noAccess: closed.code === NO_ACCESS });
        return;
      }
      const ceiling = BACKOFF[Math.min(this.#attempt, BACKOFF.length - 1)] ?? 0;
      this.#attempt += 1;
      this.#update({ status: "connecting" });
      this.#timer = setTimeout(
        () => {
          this.#timer = null;
          this.#connect();
        },
        ceiling / 2 + (Math.random() * ceiling) / 2,
      );
    };
  }

  /**
   * Asks for a fresh token after the server stopped knowing who is asking, and connects again
   * with it, unless the session's own refresh already did, or the store was closed meanwhile.
   */
  #renewAndReconnect(renew: () => Promise<boolean>): void {
    this.#update({ status: "connecting" });
    const done = (renewed: boolean): void => {
      if (this.#stopped || this.#socket !== null || this.#timer !== null) {
        return; // closed, or connected again by the refresh's own event
      }
      if (renewed) {
        this.#attempt = 0;
        this.#connect();
      } else {
        this.#settleAll();
        this.#update({ status: "closed" });
      }
    };
    void renew().then(done, () => done(false));
  }

  /**
   * The server closed the connection for a message past its limit, lower than `COMMAND_BYTES`: of
   * the commands sent on it, the largest is the one it was, and is refused, not sent again.
   */
  #refuseLargest(): void {
    const id = largestSent(this.#pending);
    const pending = id === undefined ? undefined : this.#pending.get(id);
    if (id !== undefined && pending !== undefined) {
      this.#pending.delete(id);
      pending.settle({ outcome: "refused", result: this.protocol.refusal(id, "too_large") });
    }
  }

  #receive(frame: Frame): void {
    const classified = this.protocol.classify(frame);
    switch (classified.kind) {
      case "welcome": {
        // Told to reset, the store starts over, and still holds what the welcome says, such as
        // the runs under way; joined at the head, it goes on from there.
        const reset = classified.reset && !this.#fromHead;
        const base = reset ? this.protocol.initial() : this.#current.state;
        const state = this.protocol.welcome?.(base, frame) ?? base;
        const seq = this.#fromHead ? classified.headSeq : reset ? 0 : this.#current.seq;
        this.#fromHead = false;
        this.#update({ state, seq, status: "replaying" });
        // Commands sent before the drop and still unanswered go again, with their ids.
        for (const id of this.#pending.keys()) {
          this.#transmit(id);
        }
        return;
      }
      case "replay_complete":
        this.#renewable = true;
        clearTimeout(this.#stable ?? undefined);
        this.#stable = setTimeout(() => {
          this.#attempt = 0;
        }, STABLE);
        this.#update({ status: "live" });
        return;
      case "event": {
        const { envelope } = classified;
        if (envelope.seq <= this.#current.seq) {
          return; // already applied: a frame sent twice, or a replay overlapping a tail
        }
        this.#update({
          state: this.protocol.apply(this.#current.state, envelope),
          seq: envelope.seq,
        });
        if (this.#current.status === "live") {
          for (const listener of this.#live) {
            listener(envelope);
          }
        }
        return;
      }
      case "result":
        this.#settle(classified.result);
        return;
      case "error":
        this.#update({ error: classified.message });
        // An error frame that names its command settles that one alone. One that names none, as
        // a server older than the page sends for a frame it can't read, may be of any command
        // sent and not yet answered, and a command that was carried out gets no result for it to
        // wait for: each is settled as unsure, not as refused, which would say it wasn't done.
        // A result that comes later finds no one waiting. Sent again under the same ids, it is
        // carried out once (see `#settle`).
        for (const [id, pending] of [...this.#pending]) {
          if (pending.sent > 0 && (classified.commandId == null || classified.commandId === id)) {
            this.#pending.delete(id);
            pending.settle({ outcome: "closed", unsure: classified.message });
          }
        }
        return;
      case "other":
        // A run's frames come many a second: the state takes each at once, and what reads it
        // hears once a frame is drawn, so a stream of deltas is drawn once per frame.
        this.#update({ state: this.protocol.other(this.#current.state, classified.frame) }, true);
        return;
      default:
        classified satisfies never;
    }
  }

  #transmit(commandId: string): void {
    const pending = this.#pending.get(commandId);
    if (!(pending && this.#socket)) {
      return;
    }
    pending.sent += 1;
    this.#socket.send(commandFrame(commandId, pending.command));
  }

  #settle(result: R): void {
    const pending = this.#pending.get(result.command_id);
    if (!pending) {
      return;
    }
    this.#pending.delete(result.command_id);
    // A create sent again after a drop, refused because its id is used: the first try made it.
    const madeEarlier =
      pending.sent > 1 &&
      this.protocol.creates(pending.command) &&
      result.rejection?.type === "invalid_state" &&
      result.rejection.reason === "already_exists";
    const done = result.ok || madeEarlier;
    pending.settle({ outcome: done ? "done" : "refused", result });
    if (!done) {
      for (const listener of this.#refused) {
        listener(result);
      }
    }
  }

  /** Tells every listener, now; a telling put off until the next frame is done with it. */
  #tell(): void {
    this.#later?.();
    this.#later = null;
    for (const listener of this.#listeners) {
      listener();
    }
  }

  /** The snapshot changed; the listeners hear now, or, with `later`, once the next frame is drawn. */
  #update(change: Partial<Snapshot<State>>, later = false): void {
    const next = { ...this.#current, ...change };
    if (
      next.state === this.#current.state &&
      next.seq === this.#current.seq &&
      next.status === this.#current.status &&
      next.error === this.#current.error &&
      Boolean(next.noAccess) === Boolean(this.#current.noAccess)
    ) {
      return;
    }
    this.#current = next;
    if (!later) {
      this.#tell();
    } else if (this.#later === null) {
      this.#later = nextFrame(() => {
        this.#later = null;
        this.#tell();
      });
    }
  }
}

/**
 * Calls `fn` on the browser's next frame, or after a tenth of a second where there are none, as
 * in a test, or where the tab is hidden and draws none: whichever comes first. Returns how to
 * cancel it.
 * Read as each is asked for, so a test may give the browser's frames.
 */
const nextFrame = (fn: () => void): (() => void) => {
  const drawn = typeof requestAnimationFrame === "function";
  const cancel = () => {
    clearTimeout(timer);
    if (drawn) {
      cancelAnimationFrame(frame);
    }
  };
  const go = () => {
    cancel();
    fn();
  };
  const timer = setTimeout(go, drawn ? 100 : 16);
  const frame = drawn ? requestAnimationFrame(go) : 0;
  return cancel;
};
