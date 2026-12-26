/**
 * A file in the chat it was made in (portalr ADR-0055), and the three places it is read in: its
 * card in the chat, the pane beside a wide chat (ADR-0109), and the whole window. It is one box,
 * which changes its place on the screen and not in the page, so what is in it goes on as it was: an
 * app runs, a form keeps its answers, and an editor its file.
 */

import { type ReactElement, type ReactNode, useEffect, useRef } from "react";
import { Button, ButtonLink } from "./button";
import { cn } from "./cn";
import { useFullView } from "./full-view";
import { Heading } from "./heading";
import { Icon } from "./icon";
import { IconButton } from "./icon-button";
import { glyphs } from "./icons";
import { CAPSULE } from "./page-bar";
import { TYPE } from "./type";

/** A card in a chat, as a proposal's, a request's and a file's are. */
export const card =
  "flex flex-col gap-2 rounded-(--card-radius) as-card p-(--card-pad) text-sm phone:p-3";

/** The pane beside the chat, as one file has it or not. */
export interface Beside {
  /** Whether this file is in it. */
  readonly shown: boolean;
  /** Put this file in it. */
  readonly onShow: () => void;
  /** Someone writes in the file while it is there, so a newer one must not take its place. */
  readonly onWrite: () => void;
  /** Close it. The caller gives the focus its next place: the card may be far up the chat. */
  readonly onClose: () => void;
}

/**
 * An artifact shown in the thread it was made in, where it was made, as its kind's renderer draws
 * it, with a way to its own page (`open`): one per artifact, at its latest version. With `kind`,
 * it is named above what it draws, and has a full view of its own, which fills the window as a
 * modal dialog; an app, which names itself and has its own, takes neither (portalr ADR-0055).
 *
 * With `beside`, it can be read in the pane at the window's end. A small card then holds its place
 * in the chat.
 */
export function InlineArtifact({
  name,
  kind,
  open,
  version,
  actions,
  beside,
  children,
}: {
  /** What it is called, which names it in the log. */
  name: string;
  /** Icon buttons of its own, such as a file's download, set in its header before its page's. */
  actions?: ReactNode;
  /** What kind of thing it is, as people say it, such as "Note" or "Word document". */
  kind?: string;
  /**
   * The link to its own page, where it has its history, such as the router's: drawn as the card's
   * "Open its page", in its header with its kind, or under it without (portalr ADR-0061).
   */
  open: ReactElement | null;
  /** Which version is shown, and the link to all of them, for the pane's row. */
  version?: { readonly shown: number; readonly all: ReactElement };
  /** The pane beside the chat, where the window has room for one. */
  beside?: Beside | undefined;
  children: ReactNode;
}) {
  const { full, setFull, box, back } = useFullView();
  const close = useRef<HTMLButtonElement>(null);
  const paned = beside?.shown === true;
  const inPane = paned && !full;
  // Put there from its card, it takes the focus with it: the button that was pressed is gone.
  const asked = useRef(false);
  useEffect(() => {
    if (paned && asked.current) {
      close.current?.focus();
    }
    asked.current = false;
  }, [paned]);
  const show = beside && !paned && (
    <IconButton
      label="Show beside the chat"
      icon={glyphs.splitView}
      onClick={() => {
        asked.current = true;
        beside.onShow();
      }}
    />
  );
  const widen = kind !== undefined && (
    <IconButton
      ref={back}
      escapeThrough={full}
      label={full ? "Back to the page" : "Full view"}
      icon={full ? glyphs.minimize2 : glyphs.maximize2}
      onClick={() => setFull(!full)}
    />
  );
  const page = open && !full && (
    <IconButton label="Open its page" icon={glyphs.fileText} render={open} />
  );
  const said = kind !== undefined && (
    <div className={cn("flex min-w-0 flex-col gap-0.5", inPane && "px-5 pt-3")}>
      <p className={TYPE.note}>{kind}</p>
      <Heading level={2} look={inPane || full ? "section" : "label"} className="break-words">
        {name}
      </Heading>
    </div>
  );
  /** What holds its place in the chat while it is in the pane: its name, and where it is. */
  const placed = (
    <>
      <Icon icon={glyphs.fileText} className="text-muted" />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className={cn(TYPE.label, "truncate")}>{name}</span>
        <span className={cn(TYPE.note, "font-normal")}>
          {kind ? `${kind}, beside the chat` : "Beside the chat"}
        </span>
      </span>
    </>
  );
  return (
    <li aria-label={name} className={card}>
      {paned &&
        (kind === undefined ? (
          // An app has a full view of its own, whose way back is there: nothing opens another here.
          <span className="flex items-center gap-3">{placed}</span>
        ) : (
          <Button
            variant="ghost"
            className="-m-2 justify-start gap-3 p-2 text-start"
            onClick={() => setFull(true)}
          >
            {placed}
            <span className="sr-only">Full view</span>
            <Icon icon={glyphs.maximize2} className="text-muted" />
          </Button>
        ))}
      {inPane && (
        // The pane's glass, behind it and not on it: a blur on the box would hold what fills the
        // window from inside it, as an app's own full view does, to the pane.
        <div aria-hidden="true" className="as-file-pane as-glass rounded-(--dialog-radius)" />
      )}
      <div
        ref={box}
        className={cn(
          "flex min-w-0 flex-col gap-3",
          full && "fixed inset-0 z-50 overflow-y-auto overscroll-contain bg-paper p-4 sm:p-6",
          inPane &&
            // Over the side panel and the title's row while something in it fills the window.
            "as-file-pane z-10 overflow-y-auto overscroll-contain rounded-(--dialog-radius) pt-2 has-[[aria-modal=true]]:z-50",
        )}
        {...(full && { role: "dialog", "aria-modal": true, "aria-label": name })}
        {...(inPane && {
          role: "region",
          "aria-label": `${name}, beside the chat`,
          onInput: beside.onWrite,
        })}
      >
        {inPane ? (
          <>
            <div className="as-scroll-edge pointer-events-none sticky top-2 z-10 flex items-center justify-between gap-2 px-2 *:pointer-events-auto">
              <span className={cn(CAPSULE, "shrink-0 gap-0.5")}>
                <IconButton
                  ref={close}
                  label="Close"
                  icon={glyphs.x}
                  onClick={() => beside.onClose()}
                />
                {widen}
              </span>
              <span className={cn(CAPSULE, "min-w-0 gap-0.5")}>
                {version && (
                  <ButtonLink
                    variant="ghost"
                    size="sm"
                    className="rounded-full"
                    render={version.all}
                  >
                    Version {version.shown}
                  </ButtonLink>
                )}
                {actions}
                {page}
              </span>
            </div>
            {said}
          </>
        ) : (
          kind !== undefined && (
            <div
              className={cn(
                "flex items-start justify-between gap-3",
                // Over the start of what it names.
                full && "mx-auto w-full max-w-5xl",
              )}
            >
              {said}
              <span className="flex shrink-0 items-center gap-1">
                {/* In the full view, the way back alone (portalr ADR-0061). */}
                {!full && actions}
                {page}
                {/* Beside the chat it has its full view there: one button here is enough. */}
                {full || !show ? widen : show}
              </span>
            </div>
          )
        )}
        <div
          className={cn(
            "flex min-w-0 flex-col gap-2",
            full && "mx-auto w-full max-w-5xl",
            inPane && "px-5 pb-5",
            inPane && !said && "pt-3",
          )}
        >
          {children}
        </div>
      </div>
      {kind === undefined && !paned && (open || show) && (
        <span className="flex items-center gap-1 self-start">
          {open && (
            <ButtonLink size="sm" render={open}>
              Open its page
            </ButtonLink>
          )}
          {show}
        </span>
      )}
    </li>
  );
}
