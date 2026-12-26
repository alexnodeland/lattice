/**
 * A mini app running (portalr ADR-0051), loaded with the first app a page runs: its frame, the
 * sandbox on the apps' origin, and the bridge that answers it as the person viewing it, with the
 * host's colours and modes, its state coalesced to one version every five seconds, and the dialog
 * of the host's own, outside the frame, in which a submission or a link is confirmed. `AppFrame`
 * draws the chrome round it, and decides whether it runs.
 */

import { AlertDialog } from "@base-ui/react/alert-dialog";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert } from "../alert";
import {
  APP_BOOT,
  APP_ERROR,
  APP_STOPPED,
  Bridge,
  CALLS_A_MINUTE,
  type JsonObject,
  type Question,
  type Report,
  StateKeeper,
  type Written,
} from "../app-bridge";
import type { AppHost, ReadApp } from "../app-frame";
import type { Shown } from "../artifacts";
import { Button } from "../button";
import { cn } from "../cn";
import { actions, backdrop, description, title as heading, popup } from "../dialog";
import { inertOutside } from "../full-view";
import { Icon } from "../icon";
import { glyphs } from "../icons";
import { offSaid } from "../integrations";
import { isObject } from "../json";
import type { Sent } from "../sending";
import { submissionId } from "../submission-id";
import { TYPE } from "../type";

/**
 * The most an app's frame is in the page: twice the window's height. An app is shown whole, as
 * tall as it is, the page scrolling past it, and a scroll over it passing on to the page, since
 * the frame has nothing to scroll; only a truly large app scrolls inside its frame, or opens its
 * full view.
 */
const FITS = "200dvh";

/**
 * How long an app's document has to say it runs, in milliseconds, from its frame going into the
 * page or loading, before the card says it didn't start, rather than leave a blank frame.
 */
export const START_WITHIN = 10_000;

/** Why an app isn't running: its sandbox never said it was ready, or the app never said a word. */
type Stalled = "unanswered" | "silent";

/** The height a frame starts at, in pixels, until its app asks for another. */
const FIRST_HEIGHT = 360;

/**
 * The host's colours an app is given, by portalr's names and MCP Apps', resolved to what the
 * browser draws: the app's frame is another document, which reads none of the host's properties.
 */
const COLOURS: readonly (readonly [string, string | null])[] = [
  ["paper", "--color-background-primary"],
  ["surface", "--color-background-secondary"],
  ["wash", "--color-background-tertiary"],
  ["fg", "--color-text-primary"],
  ["muted", "--color-text-secondary"],
  ["danger", "--color-text-danger"],
  ["line", "--color-border-primary"],
  ["edge", "--color-border-secondary"],
  ["focus", "--color-ring-primary"],
  ["accent", null],
  ["on-accent", null],
  ["chart-1", null],
  ["chart-2", null],
  ["chart-3", null],
];

/** What changes the host's context: the scheme and colour-blind mode, on any element. */
const ATTRIBUTES = ["data-theme", "data-cvd"];
const MEDIA = [
  "(prefers-color-scheme: dark)",
  "(forced-colors: active)",
  "(prefers-reduced-motion: reduce)",
];

/** How the app is shown: in the page, or filling the window. */
type DisplayMode = "inline" | "fullscreen";

/** The host's context as MCP Apps' `hostContext` has it, with the modes portalr has besides. */
function hostContext(within: Element, displayMode: DisplayMode): JsonObject {
  const probe = document.createElement("span");
  within.append(probe);
  const variables: Record<string, string> = {};
  for (const [name, theirs] of COLOURS) {
    probe.style.color = `var(--${name})`;
    const colour = getComputedStyle(probe).color;
    variables[`--${name}`] = colour;
    if (theirs !== null) {
      variables[theirs] = colour;
    }
  }
  probe.remove();
  const chosen = within.closest("[data-theme]")?.getAttribute("data-theme");
  const dark =
    chosen === "dark" || (chosen !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  // The frame's size, as MCP Apps' `viewport`: the sandbox's fallback if its window measures 0.
  const { width, height } = within.getBoundingClientRect();
  return {
    theme: dark ? "dark" : "light",
    viewport: { width: Math.round(width), height: Math.round(height) },
    styles: { variables },
    displayMode,
    availableDisplayModes: ["inline", "fullscreen"],
    locale: navigator.language,
    timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    platform: "web",
    colourBlind: within.closest("[data-cvd]") !== null,
    forcedColours: matchMedia("(forced-colors: active)").matches,
    reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
  };
}

/**
 * A report as one line of plain text: what it says, where, and what its policy refused. A look at
 * what the app drew ends with the size of its frame in the page, `outer`, and its container's width.
 */
function reportLine({ method, params }: Report, frame: Element, container: number): string {
  if (method === APP_BOOT) {
    const said = Object.entries(params).map(([name, value]) => `${name}=${value}`);
    const { width, height } = frame.getBoundingClientRect();
    return `boot: ${said.join(" ")} outer=${width}x${height} container=${container}`;
  }
  if (method === APP_STOPPED) {
    return params.stopped === "yes"
      ? "stopped: no frame came in the 2 s after an error"
      : "running: frames came after an error";
  }
  if (params.message === MASKED) {
    return "error: the app threw an error; this browser doesn't say which";
  }
  const where = params.source ? ` at ${params.source}:${params.line ?? 0}` : "";
  const refused = params.blocked ? ` (${params.blocked})` : "";
  return `${params.kind ?? "error"}: ${params.message ?? ""}${where}${refused}`;
}

/** What WebKit says of an error thrown by a callback the sandbox couldn't wrap. */
const MASKED = "Script error.";

/**
 * The app's latest error, as it said it, its line in the report, and whether a frame loop that ran
 * before it stopped: `true` only where the sandbox saw one stop, never inferred here.
 */
type Fault = {
  readonly message: string;
  readonly stack: string;
  readonly line: string;
  readonly stopped: boolean;
};

/**
 * A sentence to hand the assistant: what the app did, and its error, the app's own text. Nothing
 * is sent: the person pastes it where they choose.
 */
function forAssistant({ message, stopped }: Fault): string {
  const did = stopped ? "The app froze after an error" : "The app threw an error";
  return message === MASKED
    ? `${did} that the browser didn't name. Please find the cause and fix it.`
    : `${did}: ${message.replace(/\.$/, "")}. Please find the cause and fix it.`;
}

/** A question open, and how its answer, yes or no, reaches the bridge. */
type Asking = Question & { readonly settle: (yes: boolean) => void };

/** Why an app's state wasn't saved, said of the workspace or the viewer, never of the app. */
function unsaved(rejection: unknown): string {
  if (isObject(rejection) && rejection.type === "not_enabled") {
    return `${offSaid("ui:mini-apps")} What you did in the app isn't saved.`;
  }
  if (isObject(rejection) && rejection.type === "forbidden") {
    return "You can't change this app, so what you do in it isn't saved.";
  }
  return "What you did in the app couldn't be saved.";
}

/** How a write of the state ended, as the bridge's state keeper reads it. */
async function written(sent: Sent): Promise<Written> {
  const settled = await sent;
  if (settled.outcome === "done") {
    return "done";
  }
  const rejection = settled.result?.rejection;
  return isObject(rejection) && rejection.type === "version_conflict"
    ? "stale"
    : { refused: rejection ?? settled.outcome };
}

/** The app running: its frame, the bridge's answers, and what the person is asked. */
export function Running({
  app,
  shown,
  host,
  origin,
  after,
  label,
  submitsNothing,
}: {
  app: ReadApp;
  shown: Shown;
  host: AppHost;
  origin: string;
  after: string;
  /** Why nothing is submitted from it, as from a preview; said to the app before asking anyone. */
  submitsNothing?: string;
  /** What the host says of the app, which its full view shows outside the frame too. */
  label: string;
}) {
  // The frame itself, so the bridge starts again with a new one, as when the HTML changes.
  const [element, setElement] = useState<HTMLIFrameElement | null>(null);
  const [height, setHeight] = useState(FIRST_HEIGHT);
  // The frame's width in pixels, its container's, rather than a percentage: 0 until measured.
  const [width, setWidth] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const within = box.current;
    if (within === null) {
      return;
    }
    const observer = new ResizeObserver(() => {
      setWidth(within.clientWidth);
      bridged.current?.contextChanged();
    });
    observer.observe(within);
    return () => observer.disconnect();
  }, []);
  const [failure, setFailure] = useState<string | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  // The question open, read at once by the bridge, which a state would give a render late.
  const open = useRef<Asking | null>(null);
  const [quieted, setQuieted] = useState(false);
  const [stalled, setStalled] = useState<Stalled | null>(null);
  // What the app's document reported went wrong, and whether it drew nothing: shown, never kept.
  const [problems, setProblems] = useState<readonly string[]>([]);
  const [blank, setBlank] = useState(false);
  // The app's latest error, and whether a copy of it for the assistant was made or must be by hand.
  const [fault, setFault] = useState<Fault | null>(null);
  const [copied, setCopied] = useState<"done" | "by hand" | null>(null);
  // The app's latest look at what it drew, shown quietly under it once said.
  const [boot, setBoot] = useState<string | null>(null);
  const [run, setRun] = useState({ html: app.html, count: 0 });
  // A new version's HTML runs afresh; its state alone changing does not.
  if (run.html !== app.html) {
    setRun({ html: app.html, count: run.count + 1 });
  }
  const keeper = useRef<StateKeeper | null>(null);
  const head = useRef({ app, shown, submitsNothing });
  head.current = { app, shown, submitsNothing };
  // Filling the window, or in the page: the frame stays where it is, so the app runs on.
  const [full, setFull] = useState(false);
  const mode = useRef<DisplayMode>("inline");
  const bridged = useRef<Bridge | null>(null);
  const dialog = useRef<HTMLDivElement>(null);
  const back = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    mode.current = full ? "fullscreen" : "inline";
    bridged.current?.contextChanged();
    const within = dialog.current;
    if (!full || within === null) {
      return;
    }
    // A modal: the page behind it inert, and the way back focused first. Escape in the page
    // leaves it, unless a question is open or something else took it; Escape inside the frame
    // is the app's, as every key there is, so the way back stays in sight above it.
    const restore = inertOutside(within);
    back.current?.focus();
    const leave = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented && open.current === null) {
        setFull(false);
      }
    };
    addEventListener("keydown", leave);
    return () => {
      removeEventListener("keydown", leave);
      restore();
    };
  }, [full]);

  useEffect(() => {
    keeper.current?.rebase({ state: app.state, version: shown.version });
  }, [app.state, shown.version]);

  // A layout effect, in the same task as the frame went into the page, so the bridge listens
  // before anything the sandbox says can arrive, and hears its page load.
  useLayoutEffect(() => {
    if (element === null) {
      return;
    }
    // Whether the sandbox said it was ready, and the app's document that it runs. `ran` isn't
    // cleared on a later load: the app's frame can say it runs before its sandbox's load fires.
    let ready = false;
    let ran = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const time = () => {
      clearTimeout(timer);
      timer = setTimeout(() => ran || setStalled(ready ? "silent" : "unanswered"), START_WITHIN);
    };
    setStalled(null);
    setProblems([]);
    setBlank(false);
    setBoot(null);
    setFault(null);
    setCopied(null);
    time(); // a frame that never loads is timed too
    const { id } = head.current.shown;
    const kept = new StateKeeper(
      { state: head.current.app.state, version: head.current.shown.version },
      (state, version) => written(host.setState(id, version, state)),
      (rejection) => setFailure(unsaved(rejection)),
    );
    keeper.current = kept;
    const source = element.contentWindow;
    const bridge = new Bridge({
      source,
      origin,
      post: (message) => element.contentWindow?.postMessage(message, origin),
      state: kept,
      host: {
        app: () => ({ title: head.current.app.title, html: head.current.app.html }),
        submitsNothing: () => head.current.submitsNothing,
        context: () => hostContext(element, mode.current),
        ask: (question) =>
          new Promise<boolean>((settle) => {
            if (open.current !== null) {
              settle(false); // one question at a time: a second is declined
              return;
            }
            open.current = { ...question, settle };
            setAsking(open.current);
          }),
        submit: async (values) => {
          const nonce = crypto.randomUUID();
          const { id: appId, version } = head.current.shown;
          const submission = await submissionId(appId, { submissions: "many", nonce });
          const sent = await host.submit(submission, { app_id: appId, version, values, nonce });
          return sent.outcome === "done" ? submission : null;
        },
        open: (url) => window.open(url, "_blank", "noopener,noreferrer"),
        resize: setHeight,
        quieted: () => setQuieted(true),
        ready: () => {
          ready = true;
          time(); // a sandbox that answers late is given its time from then
        },
        started: () => {
          ran = true;
          setStalled(null);
        },
        reported: (report) => {
          // For the browser's own console, where a person debugging the app looks; nothing else.
          const line = reportLine(report, element, box.current?.clientWidth ?? 0);
          console.warn(`[app-frame] ${line}`);
          if (report.method === APP_BOOT) {
            setBoot(line);
            const { drawn } = report.params;
            if (drawn === "nothing" || drawn === "something") {
              setBlank(drawn === "nothing");
            }
            return;
          }
          const { kind, message, stack, stopped } = report.params;
          // The error a stopped loop died of comes with the word that it stopped, so no report
          // before it can crowd it out; a later error, as a tap on the broken game, isn't it.
          const said = (now: Fault | null, line: string): Fault =>
            message === undefined || now?.message === message
              ? { ...(now as Fault), stopped: stopped === "yes" }
              : {
                  message: String(message),
                  stack: String(stack ?? ""),
                  line,
                  stopped: stopped === "yes",
                };
          if (report.method === APP_STOPPED) {
            const errorLine = reportLine(
              { method: APP_ERROR, params: { kind: "error", message: message ?? "" } },
              element,
              0,
            );
            setFault((now) => (now === null && message === undefined ? now : said(now, errorLine)));
            return;
          }
          if (kind === "error" || kind === "rejection") {
            setFault((now) =>
              now?.stopped
                ? now
                : {
                    message: String(message ?? ""),
                    stack: String(stack ?? ""),
                    line,
                    stopped: false,
                  },
            );
          }
          setProblems((now) => (now.includes(line) ? now : [...now, line]));
        },
      },
    });
    bridged.current = bridge;
    const heard = (event: MessageEvent) => bridge.heard(event);
    addEventListener("message", heard);
    // Its page loaded, so a sandbox listens: given the app, if its ready was missed, and timed.
    const loaded = () => {
      if (element.contentWindow !== source) {
        // Moved in the page, as its card moves down a chat when the app is updated, the frame has
        // a new window, which this bridge doesn't hear: a new frame, and a bridge of its own.
        setRun((now) => ({ ...now, count: now.count + 1 }));
        return;
      }
      bridge.give();
      time();
    };
    element.addEventListener("load", loaded);

    // The host's colours and modes, sent again whenever they change.
    const changed = () => bridge.contextChanged();
    const observer = new MutationObserver(changed);
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ATTRIBUTES,
      subtree: true,
    });
    const media = MEDIA.map((query) => matchMedia(query));
    for (const each of media) {
      each.addEventListener("change", changed);
    }
    return () => {
      removeEventListener("message", heard);
      element.removeEventListener("load", loaded);
      clearTimeout(timer);
      observer.disconnect();
      for (const each of media) {
        each.removeEventListener("change", changed);
      }
      kept.stop();
      keeper.current = null;
      bridged.current = null;
      open.current?.settle(false);
      open.current = null;
    };
  }, [element, host, origin]);

  const again = () => setRun({ ...run, count: run.count + 1 });
  // The sentence to copy by hand, selected once as it is shown, never again on a later render.
  const byHand = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (copied === "by hand" && byHand.current !== null) {
      getSelection()?.selectAllChildren(byHand.current);
    }
  }, [copied]);
  // What the card says isn't said again in the report under it.
  const listed = problems.filter((line) => line !== fault?.line);
  const looked = fault === null ? boot : null;
  const copy = async (sentence: string) => {
    try {
      await navigator.clipboard.writeText(sentence);
      setCopied("done");
    } catch {
      setCopied("by hand"); // no clipboard here, as over plain HTTP: the sentence is selected instead
    }
  };
  const settle = (yes: boolean) => {
    open.current?.settle(yes);
    open.current = null;
    setAsking(null);
  };
  return (
    <>
      <a
        href={`#${CSS.escape(after)}`}
        className="sr-only text-accent underline focus-visible:not-sr-only focus-visible:outline-(length:--focus-width) focus-visible:outline-focus"
      >
        Skip past {app.title}
      </a>
      <div
        ref={dialog}
        className={cn("flex flex-col gap-2", full && "fixed inset-0 z-50 bg-paper p-4")}
        {...(full && { role: "dialog", "aria-modal": true, "aria-label": app.title })}
      >
        <div className="flex items-start justify-between gap-3">
          {full && (
            <div className="flex min-w-0 flex-col gap-0.5">
              <p className={TYPE.label}>{app.title}</p>
              <p className={TYPE.note}>{label}</p>
              <p className="line-clamp-2 text-fg text-sm">{app.summary}</p>
            </div>
          )}
          <Button
            ref={back}
            variant="ghost"
            className="ml-auto shrink-0 border-line px-2 py-1 text-xs"
            onClick={() => setFull(!full)}
          >
            <Icon icon={full ? glyphs.minimize2 : glyphs.maximize2} className="size-3.5" />
            {full ? "Back to the page" : "Full view"}
          </Button>
        </div>
        <div
          ref={box}
          className={cn(
            "overflow-hidden rounded-lg border-2 border-edge bg-paper forced-colors:border-[CanvasText]",
            full && "flex min-h-0 flex-1 flex-col",
          )}
        >
          <iframe
            key={run.count}
            ref={setElement}
            title={`${app.title}: an app made by the agent`}
            src={`${origin}/?host=${encodeURIComponent(location.origin)}`}
            sandbox="allow-scripts allow-same-origin"
            referrerPolicy="no-referrer"
            className={cn("block w-full", full && "min-h-0 flex-1")}
            style={
              full
                ? undefined
                : { width: width || undefined, height: height || FIRST_HEIGHT, maxHeight: FITS }
            }
          />
        </div>
      </div>
      <p id={after} tabIndex={-1} className="sr-only">
        End of {app.title}.
      </p>
      {stalled && (
        <Alert tone="error">
          <span className="flex flex-col items-start gap-2">
            <span>
              This app didn't start. Nothing it held is lost. Try again, or ask the agent to rebuild
              it.
            </span>
            <details className="text-muted text-xs">
              <summary>Details</summary>
              {stalled === "silent"
                ? `Its sandbox at ${origin} answered, but the app in it never said it runs.`
                : `Its sandbox at ${origin} didn't answer.`}
            </details>
            <Button variant="secondary" className="px-2 py-1 text-xs" onClick={again}>
              Try again
            </Button>
          </span>
        </Alert>
      )}
      {blank && !stalled && (
        <Alert tone="warn">
          <span className="flex flex-col items-start gap-2">
            <span>
              The app hasn't drawn anything yet. Try again, or ask the agent to rebuild it.
            </span>
            <Button variant="secondary" className="px-2 py-1 text-xs" onClick={again}>
              Try again
            </Button>
          </span>
        </Alert>
      )}
      {fault !== null && (
        <Alert tone={fault.stopped ? "error" : "warn"}>
          <span className="flex flex-col items-start gap-2">
            <span className="font-medium">
              {fault.stopped ? "The app stopped after an error" : "The app reported an error"}
            </span>
            <code className="break-words font-mono text-xs">
              {fault.message === MASKED ? "This browser doesn't say which error." : fault.message}
            </code>
            {(fault.stack || boot) && (
              <details className="text-muted text-xs">
                <summary className="min-h-(--disclosure-target) cursor-pointer">Details</summary>
                <ul className="flex flex-col gap-1 break-words font-mono">
                  {fault.stack && <li>{fault.stack}</li>}
                  {boot && <li>{boot}</li>}
                </ul>
              </details>
            )}
            <span className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={again}>
                Reload app
              </Button>
              <Button variant="secondary" onClick={() => copy(forAssistant(fault))}>
                Copy the error for the assistant
              </Button>
            </span>
            <span aria-live="polite" className="text-muted text-xs">
              {copied === "done" && "Copied. Paste it into your message to the assistant."}
              {copied === "by hand" && "This browser didn't let the page copy. Copy this instead:"}
            </span>
            {copied === "by hand" && (
              <span ref={byHand} className="text-xs">
                {forAssistant(fault)}
              </span>
            )}
          </span>
        </Alert>
      )}
      {(listed.length > 0 || looked !== null) && (
        <details className="text-muted text-xs">
          <summary>
            {listed.length > 0 ? "The app reported a problem" : "What the app reported"}
          </summary>
          <ul className="mt-1 flex flex-col gap-1 break-all font-mono">
            {listed.map((line) => (
              <li key={line}>{line}</li>
            ))}
            {looked !== null && <li>{looked}</li>}
          </ul>
        </details>
      )}
      {quieted && (
        <Alert tone="warn">
          This app sent more than {CALLS_A_MINUTE} messages in a minute, so it isn't answered for
          now.
        </Alert>
      )}
      {failure && <Alert tone="warn">{failure}</Alert>}
      <AlertDialog.Root open={asking !== null} onOpenChange={(open) => open || settle(false)}>
        <AlertDialog.Portal>
          <AlertDialog.Backdrop className={backdrop} />
          <AlertDialog.Popup className={popup}>
            {asking?.kind === "submit" && (
              <>
                <AlertDialog.Title className={heading}>
                  Send this from {app.title}?
                </AlertDialog.Title>
                <AlertDialog.Description className={description}>
                  The app made by the agent asks to send this, as you, to this chat.
                </AlertDialog.Description>
                <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-md bg-wash p-3 font-mono text-fg text-xs">
                  {JSON.stringify(asking.values, null, 2)}
                </pre>
              </>
            )}
            {asking?.kind === "link" && (
              <>
                <AlertDialog.Title className={heading}>Open this link?</AlertDialog.Title>
                <AlertDialog.Description className={description}>
                  The app made by the agent asks to open it in a new tab.
                </AlertDialog.Description>
                <p className="break-all font-mono text-fg text-sm">{asking.url}</p>
              </>
            )}
            <div className={actions}>
              <AlertDialog.Close render={<Button variant="secondary" />}>
                {asking?.kind === "link" ? "Don't open it" : "Don't send it"}
              </AlertDialog.Close>
              <Button onClick={() => settle(true)}>
                {asking?.kind === "link" ? "Open the link" : "Send it"}
              </Button>
            </div>
          </AlertDialog.Popup>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </>
  );
}
