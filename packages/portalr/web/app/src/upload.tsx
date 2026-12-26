/**
 * Uploading files as new native files (native files ADR-0017): chosen or dropped, several at once,
 * each sent in turn with how far it has gone, stoppable, and what came of it said in words. Each
 * file's kind is the one whose extension its name has, among those the workspace takes; one of no
 * kind, of several, of an app that is off, or too large never goes. The bytes go from the reader's
 * disk to artifactr's route as they are: the portal never reads them. Each file is sent with an id
 * chosen once, so one sent again after an answer that never came is never made twice.
 *
 * Shown only to those who may upload; what the workspace takes is read again every half minute,
 * as the kill switch reads its integrations, so an app switched off is soon off here too.
 */

import { newArtifactId, type UploadAnswer, uploadFile } from "@portalr/client";
import {
  Alert,
  Disclosure,
  DropAnywhere,
  FileButton,
  FileChooser,
  fileSize,
  glyphs,
  IconButton,
  plainName,
  TextLink,
  type UploadItem,
  UploadList,
} from "@portalr/ui";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { Context } from "./context";
import { NATIVE } from "./native";

type Kinds = readonly { readonly kind: string; readonly extensions: readonly string[] }[];

/** A file on the list, with what sending it needs. */
interface Queued extends UploadItem {
  readonly file: File;
  readonly kind: string;
  /** The id it is made with, chosen once, so that sending it again makes nothing twice. */
  readonly artifact: string;
  /** How many times it was sent again. */
  readonly tries: number;
}

/** How many times a file the app couldn't finish is offered to be sent again. */
const RETRIES = 2;

/** The app that reads a kind, as people call it, such as "WordCraft". */
export const appOf = (kind: string) => NATIVE.get(kind)?.app ?? kind;

/** The kinds whose extension a file's name has: none, one, or, ambiguously, several. */
export function kindsOf(name: string, kinds: Kinds): string[] {
  const extension = name.match(/\.[^.]+$/)?.[0]?.toLowerCase();
  return kinds
    .filter((kind) => kind.extensions.some((e) => e.toLowerCase() === extension))
    .map((kind) => kind.kind);
}

/** The most extensions a refusal names before it says how many more there are. */
const NAMED = 6;

/**
 * What a refusal says a workspace takes, inline: its extensions as the server sent them, each once
 * (the first spelling of those that differ only by case), at most `NAMED` of them and how many
 * more, as ".docx, .pdf, or .fcproj". Null when it takes none.
 */
export function takenSaid(extensions: readonly string[]): string | null {
  const seen = new Map<string, string>();
  for (const extension of extensions) {
    if (!seen.has(extension.toLowerCase())) {
      seen.set(extension.toLowerCase(), extension);
    }
  }
  const once = [...seen.values()];
  if (once.length === 0) {
    return null;
  }
  const named =
    once.length > NAMED ? [...once.slice(0, NAMED - 1), `${once.length - NAMED + 1} more`] : once;
  return new Intl.ListFormat("en", { type: "disjunction" }).format(named);
}

/**
 * Why an upload wasn't done, as the reader can act on it, and whether sending it again may do it:
 * never the app's own words, which a file can shape, nor the server's beyond its own.
 */
export function uploadRefused(
  answer: Exclude<UploadAnswer, { outcome: "done" }>,
  name: string,
  app: string,
  limit: number,
): { text: string; again: boolean } {
  const room = answer.quota?.startsWith("tenant") ? "Your organisation" : "This workspace";
  const what = answer.quota?.endsWith("files") ? "as many files" : "as much";
  switch (answer.status) {
    case 0:
      return {
        text: `${name} wasn't uploaded: the connection ended, or it was stopped, before the server answered. It may have arrived: trying again never makes it twice.`,
        again: true,
      };
    case 401:
      return {
        text: `${name} wasn't uploaded: you're signed out. Sign in, then try again.`,
        again: false,
      };
    case 403:
      return {
        text: `${name} wasn't uploaded: you can't upload files in this workspace.`,
        again: false,
      };
    case 408:
      return {
        text: `${name} wasn't uploaded: the upload was too slow and was stopped. Try again.`,
        again: true,
      };
    case 409:
      return answer.type === "not_enabled"
        ? { text: `${name} wasn't uploaded: ${app} is off in this workspace.`, again: false }
        : {
            text: `${name} wasn't uploaded: another file already has its id. Choose it again to upload it anew.`,
            again: false,
          };
    case 413:
      return answer.type === "over_quota"
        ? {
            text: `${name} wasn't uploaded: ${room} already holds ${what} as it may. Ask an admin for more room.`,
            again: false,
          }
        : { text: `${name} is larger than the ${fileSize(limit)} an upload takes.`, again: false };
    case 422:
      return {
        text: `${app} couldn't read ${name}: it may be damaged, or not the kind of file its name says.`,
        again: false,
      };
    case 429:
      return answer.type === "busy"
        ? {
            text: `${name} wasn't uploaded: the server is busy with other files just now. Try again in a few seconds.`,
            again: true,
          }
        : {
            text: `${name} wasn't uploaded: you've started many uploads in the last minute. Try again in a minute.`,
            again: true,
          };
    case 503:
      return {
        text: `${app} couldn't finish reading ${name}. Try again in a moment.`,
        again: true,
      };
    default:
      return { text: `${name} wasn't uploaded: the server refused it.`, again: false };
  }
}

/** A row of the message box's own, over the words. */
const ABOVE = "order-first basis-full";

/** What is said where no app for files is on. */
const NO_APP =
  "No app for files is on in this workspace: an admin can switch one on in its integrations.";

/** What a page of files places for itself: nothing of it where the reader may not upload. */
export interface Uploads {
  /** The button that chooses files; while it is there, they may be dropped on the page too. */
  readonly button: ReactNode;
  /** What is going, and what came of it; or why nothing can be sent. */
  readonly going: ReactNode;
  /** Which files are taken, and how large, folded. */
  readonly taken: ReactNode;
}

export function Uploader({
  context,
  tenant,
  workspace,
  thread,
  attach = false,
  files = null,
  children,
}: {
  context: Context;
  tenant: string;
  workspace: string;
  /** The thread the files are made in, if any. */
  thread?: string;
  /**
   * In a chat's message box: a "+" that opens the system's chooser at once, and what is going in a
   * row of its own over the words, rather than a zone at the page's end (portalr ADR-0106).
   */
  attach?: boolean;
  /** Files dropped on the composer, taken as chosen ones. */
  files?: FileList | null;
  /** On a page of files, the page, given the uploader's parts to place (portalr ADR-0110). */
  children?: (uploads: Uploads) => ReactNode;
}) {
  const { data: offered } = useQuery(context.queries.files.uploads(tenant, workspace));
  const [items, setItems] = useState<readonly Queued[]>([]);
  const [announced, setAnnounced] = useState("");
  const going = useRef<string | null>(null);
  const stop = useRef<AbortController | null>(null);
  // A file still going is lost by leaving or reloading the page, a new version's Reload too:
  // the browser asks first, as for an unsent message (portalr ADR-0058).
  const uploading = items.some((item) => item.state === "waiting" || item.state === "sending");
  useEffect(() => {
    if (!uploading) {
      return;
    }
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener("beforeunload", ask);
    return () => removeEventListener("beforeunload", ask);
  }, [uploading]);
  const update = (id: string, change: Partial<Queued>) =>
    setItems((now) => now.map((item) => (item.id === id ? { ...item, ...change } : item)));

  const send = async (item: Queued, limit: number) => {
    going.current = item.id;
    stop.current = new AbortController();
    update(item.id, { state: "sending", sent: 0, said: undefined });
    setAnnounced(`Uploading ${item.name}.`);
    const answer = await uploadFile({
      surface: context.config.surfaces.artifactr,
      session: context.signed.session(),
      tenant,
      workspace,
      kind: item.kind,
      name: item.name,
      artifact: item.artifact,
      ...(thread !== undefined && { thread }),
      file: item.file,
      onProgress: (sent) => update(item.id, { sent }),
      signal: stop.current.signal,
      unsigned: () => void context.signed.signOut(),
    });
    going.current = null;
    const app = appOf(item.kind);
    if (answer.outcome === "refused") {
      const { text, again } = uploadRefused(answer, item.name, app, limit);
      // The app crashing or timing out again and again is the file, not a blip: offered twice.
      const more = answer.status !== 503 || item.tries < RETRIES;
      update(item.id, { state: "failed", said: text, tone: "error", again: again && more });
      setAnnounced(text);
      return;
    }
    const text = {
      applied: `Uploaded ${item.name}.`,
      proposed: `${item.name} is a proposal, for an editor to accept:`,
      unchanged: `${item.name} was uploaded already: nothing new was made.`,
    }[answer.result.outcome];
    update(item.id, { state: "done", said: done(text, answer.result.outcome), tone: "info" });
    setAnnounced(text);
  };

  const done = (text: string, outcome: "applied" | "proposed" | "unchanged"): ReactNode =>
    outcome === "proposed" ? (
      <>
        {text}{" "}
        <TextLink
          render={<Link to="/t/$tenant/w/$workspace/proposals" params={{ tenant, workspace }} />}
        >
          the workspace's proposals
        </TextLink>
        .
      </>
    ) : (
      text
    );

  // Leaving the page stops the file going: the server may still have taken what was sent.
  useEffect(() => () => stop.current?.abort(), []);

  // One file at a time, in the order chosen: the next waits until the last has its answer.
  // `send` is each render's own, so this runs after every render; a file going stops it at once.
  useEffect(() => {
    if (offered === undefined || going.current !== null) {
      return;
    }
    const next = items.find((item) => item.state === "waiting");
    if (next !== undefined) {
      void send(next, offered.limit);
    }
  }, [items, offered, send]);

  const hinted = useId();
  const listed = useId();
  const chooser = useRef<HTMLInputElement>(null);
  // Asked to add files where no app for any is on: said, rather than a chooser that takes none.
  const [none, setNone] = useState(false);
  // This render's `choose`, for files dropped on the composer: each is chosen, and the list
  // shows it going. Each drop is a new FileList, and the files it holds are taken once.
  const choosing = useRef<(file: File) => void>(() => {});
  useEffect(() => {
    if (files && files.length > 0) {
      for (const file of Array.from(files)) {
        choosing.current(file);
      }
    }
  }, [files]);

  if (offered === undefined || !offered.allowed) {
    if (children) {
      return children({ button: null, going: null, taken: null });
    }
    // Dropped on the composer all the same: said, rather than lost without a word.
    return attach && files && files.length > 0 ? (
      <div className={ABOVE}>
        <Alert tone="error">
          {offered === undefined
            ? "Files can't be added until the chat's apps are read: try again in a moment."
            : "You can't add files to this chat."}
        </Alert>
      </div>
    ) : null;
  }
  const on = offered.kinds.filter((kind) => kind.enabled);
  const extensions = on.flatMap((kind) => kind.extensions);
  const takes = takenSaid(extensions);
  const choose = (file: File) => {
    const name = plainName(file.name);
    const kinds = kindsOf(file.name, offered.kinds);
    const [kind] = kinds;
    // A kind's own limit, below the upload's where its app takes smaller files.
    const most = offered.kinds.find((k) => k.kind === kind)?.limit ?? offered.limit;
    const problem =
      kind === undefined
        ? takes === null
          ? `${name} isn't a kind of file this workspace takes.`
          : `${name} isn't a kind of file this workspace takes: it takes ${takes}.`
        : kinds.length > 1
          ? `${name} could be several kinds of file, so it can't be told which to make.`
          : !on.some((k) => k.kind === kind)
            ? `${appOf(kind)} is off in this workspace, so ${name} can't be uploaded.`
            : file.size > most
              ? `${name} is ${fileSize(file.size)}: the largest file of its kind an upload takes is ${fileSize(most)}.`
              : null;
    const item: Queued = {
      id: newArtifactId(),
      name,
      size: file.size,
      file,
      kind: kind ?? "",
      artifact: newArtifactId(),
      tries: 0,
      ...(problem === null
        ? { state: "waiting" }
        : { state: "failed", said: problem, tone: "error", again: false }),
    };
    if (problem !== null) {
      setAnnounced(problem);
    }
    setItems((now) => [...now, item]);
  };
  // The kinds' extensions by the largest file each takes, the largest first: ".docx, .pdf up to
  // 26 MB each; .fcproj up to 2.1 MB each".
  const byLimit = new Map<number, string[]>();
  for (const kind of on) {
    byLimit.set(kind.limit, [...(byLimit.get(kind.limit) ?? []), ...kind.extensions]);
  }
  // The most a file may be, said beside the zone; each kind and its own limit, folded.
  const most = Math.max(0, ...byLimit.keys());
  const sizes = [...byLimit]
    .sort(([a], [b]) => b - a)
    .map(([most, shown]) => `${shown.join(", ")}, up to ${fileSize(most)} each`)
    .join("; ");
  const list = (
    <UploadList
      items={items}
      onStop={() => stop.current?.abort()}
      onRemove={(id) => setItems((now) => now.filter((item) => item.id !== id))}
      onRetry={(id) =>
        setItems((now) =>
          now.map((item) =>
            item.id === id
              ? { ...item, state: "waiting", said: undefined, tries: item.tries + 1 }
              : item,
          ),
        )
      }
    />
  );
  const status = (
    <p role="status" className="sr-only">
      {announced}
    </p>
  );
  choosing.current = choose;
  if (attach) {
    return (
      <>
        <IconButton
          label="Add files"
          icon={glyphs.plus}
          onClick={() => (on.length === 0 ? setNone(true) : chooser.current?.click())}
        />
        {/* Out of sight, and the "+" is its way in: the same files again are a change too. */}
        <input
          ref={chooser}
          type="file"
          accept={extensions.join(",")}
          multiple
          tabIndex={-1}
          aria-hidden="true"
          className="sr-only"
          onClick={(event) => {
            event.currentTarget.value = "";
          }}
          onChange={(event) => Array.from(event.currentTarget.files ?? []).forEach(choose)}
        />
        {(items.length > 0 || (none && on.length === 0)) && (
          <div className={ABOVE}>
            {none && on.length === 0 && <Alert>{NO_APP}</Alert>}
            {list}
          </div>
        )}
        {status}
      </>
    );
  }
  if (children) {
    const off = on.length === 0;
    return children({
      button: (
        <>
          <FileButton
            label="Upload files"
            accept={extensions.join(",")}
            multiple
            disabled={off}
            aria-describedby={off ? hinted : `${hinted} ${listed}`}
            onFiles={(chosen) => Array.from(chosen ?? []).forEach(choose)}
          />
          {!off && (
            <>
              <span id={hinted} hidden>
                Or drop them on the page · up to {fileSize(most)}
              </span>
              <DropAnywhere label="Drop to upload" onFile={choose} />
            </>
          )}
        </>
      ),
      going: (
        <>
          {off && (
            <p id={hinted} className="text-muted text-sm">
              {NO_APP}
            </p>
          )}
          {list}
          {status}
        </>
      ),
      taken: !off && (
        <Disclosure summary="Supported files" className="text-muted text-xs">
          <span id={listed}>{sizes}.</span>
        </Disclosure>
      ),
    });
  }
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <FileChooser
        label="Add files to this chat"
        hint={on.length === 0 ? NO_APP : `up to ${fileSize(most)}`}
        types={on.length > 0 && `${sizes}.`}
        accept={extensions.join(",")}
        multiple
        disabled={on.length === 0}
        onFile={choose}
      />
      {list}
      {status}
    </div>
  );
}
