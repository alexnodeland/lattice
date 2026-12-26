import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { cn } from "./cn";
import { backdrop } from "./dialog";
import { keepTabWithin } from "./full-view";
import { IconButton } from "./icon-button";
import { glyphs } from "./icons";
import { CAPSULE, FLOATS, FrameTop } from "./page-bar";
import { SkipLink } from "./skip-link";
import { useStoredSetting } from "./stored-setting";
import { useMedia, usePhone } from "./touch";

/** From this width the panel stands beside the page; narrower, it opens over it. */
const WIDE = "(min-width: 64rem)";

/** Whether the person folded the panel away, in this browser (portalr ADR-0105). */
const FOLDED = {
  key: "portalr:side",
  parse: (stored: string | null) => stored === "folded",
  serialise: (folded: boolean) => (folded ? "folded" : null),
  apply: () => undefined,
};

const PARTS = ["start", "middle", "end"] as const;

/** The row where it is the frame's alone: it takes its room at the top of the page. */
const OWN_ROW = cn(FLOATS, "mt-[calc(var(--space-2)+env(safe-area-inset-top))]");

/**
 * The app's frame (portalr ADR-0105): a panel of glass at the window's side that holds where the
 * person is, the way to search, the places, what they keep at hand (their chats) and the account,
 * and the page beside it. From 1024 pixels it stands there until it is folded away, which the
 * browser remembers; narrower, it opens over the page and closes as a place is chosen, on Escape
 * or on a press outside it. Folded, a small pill in the corner holds the way back and `start`.
 *
 * A phone has no panel: its places are `tabs`, along the window's foot, and `bar`, what floats at
 * the top of a page that needs it, such as a chat's way back.
 *
 * A page with a `PageBar` of its own holds the row at the top, and what would float there at its
 * start, the pill or `bar.start`, is in it (portalr ADR-0108).
 */
export function SideShell({
  switcher,
  search,
  places,
  lists,
  account,
  start,
  bar,
  tabs,
  children,
}: {
  /** Where the person is, and the way to the others: a `Switcher`. */
  switcher: ReactNode;
  /** The way to search, an icon button; none, where there is nothing to search. */
  search?: ReactNode;
  /** The places, a `SideNav`; none, for a page that has none to go between. */
  places?: ReactNode;
  /** What is kept at hand under the places, each a `SideList`. */
  lists?: ReactNode;
  account: ReactNode;
  /** What stays in reach beside the search while the panel is folded, such as a new chat's link. */
  start?: ReactNode;
  /**
   * What floats at the top of the page on a phone, at its start, its middle and its end, each on
   * glass of its own; none, for a page that starts with its title.
   */
  bar?: {
    readonly start?: ReactNode;
    readonly middle?: ReactNode;
    readonly end?: ReactNode;
  } | null;
  /** A phone's places, a `Tabs`; none, on a page that is a task of its own, such as a chat. */
  tabs?: ReactNode;
  children: ReactNode;
}) {
  const phone = usePhone();
  const wide = useMedia(WIDE);
  const [folded, setFolded] = useStoredSetting(FOLDED);
  const [over, setOver] = useState(false);
  const shown = !phone && (wide ? !folded : over);
  const covers = shown && !wide;
  // Widened or narrowed, a panel that was open over the page isn't any more.
  useEffect(() => (wide ? setOver(false) : undefined), [wide]);
  const hide = useRef<HTMLButtonElement>(null);
  const show = useRef<HTMLButtonElement>(null);
  // Shown or hidden by a key, the focus goes to the button that undoes it, as the one pressed is
  // gone. A mouse's press leaves it be, or that button would show its tooltip unasked.
  const keyed = useRef(false);
  useEffect(() => {
    if (keyed.current) {
      keyed.current = false;
      (shown ? hide : show).current?.focus();
    }
  }, [shown]);
  const turn = useRef((_on: boolean, _keyed: boolean) => {});
  turn.current = (on, byKey) => {
    keyed.current = byKey;
    if (wide) {
      setFolded(!on);
    } else {
      setOver(on);
    }
  };
  // A key's press is a click with no pointer's count.
  const press = (on: boolean) => (event: { detail: number }) =>
    turn.current(on, event.detail === 0);
  // Over the page the panel is a dialog: it keeps Tab, and Escape or a place chosen closes it. A
  // menu opened from it is outside it in the document, so it keeps its own keys.
  const panel = useRef<HTMLElement | null>(null);
  const scrim = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const [within, outside] = [panel.current, scrim.current];
    if (!covers || within === null || outside === null) {
      return;
    }
    const key = (event: KeyboardEvent) => {
      keepTabWithin(within, event);
      if (event.key === "Escape" && within.contains(event.target as Node)) {
        turn.current(false, true);
      }
    };
    // Heard on the window, after the link itself: closed any sooner, the link would be gone before
    // the app's router heard of it, and the browser would load the page anew.
    const followed = ({ target }: MouseEvent) => {
      if (target instanceof Element && within.contains(target) && target.closest("a")) {
        setOver(false);
      }
    };
    const away = () => turn.current(false, false);
    // A dialog has the focus in it, whatever opened it.
    if (!within.contains(document.activeElement)) {
      within.focus();
    }
    addEventListener("keydown", key);
    addEventListener("click", followed);
    outside.addEventListener("click", away);
    return () => {
      removeEventListener("keydown", key);
      removeEventListener("click", followed);
      outside.removeEventListener("click", away);
    };
  }, [covers]);
  // How many of the page's own bars have the row at the top: one, or none.
  const [taken, setTaken] = useState(0);
  const take = useCallback(() => {
    setTaken((bars) => bars + 1);
    return () => setTaken((bars) => bars - 1);
  }, []);
  const pill = !(phone || shown) && (
    <>
      <IconButton
        ref={show}
        label="Show the panel"
        icon={glyphs.sidebar}
        aria-expanded={false}
        onClick={press(true)}
      />
      {search}
      {start}
    </>
  );
  const given = taken > 0 && (phone ? bar?.start : pill);
  const top = useMemo(() => ({ start: given, take }), [given, take]);
  // The page's own banner beside it; over it, a dialog, which a <header> may not be.
  const Panel = covers ? "div" : "header";
  return (
    <div
      className={cn(
        "min-h-dvh",
        // What is fixed at the window's end reckons its room from how much the panel takes.
        shown &&
          wide &&
          "grid grid-cols-[var(--rail-width)_minmax(0,1fr)] [--frame-start:var(--rail-width)]",
      )}
    >
      <SkipLink />
      {covers && (
        // The scrim over the page, which a press closes; the keyboard has Escape and the button.
        <div ref={scrim} aria-hidden="true" className={backdrop} />
      )}
      {shown && (
        <Panel
          ref={(node: HTMLElement | null) => {
            panel.current = node;
          }}
          data-side-panel=""
          tabIndex={covers ? -1 : undefined}
          {...(covers && { role: "dialog", "aria-modal": true, "aria-label": "Navigation" })}
          className={cn(
            "as-glass-thick flex flex-col rounded-(--dialog-radius) p-2.5 outline-none",
            covers
              ? "fixed inset-y-3 left-3 z-50 w-[min(var(--drawer-width),85vw)] transition-transform duration-(--drawer-duration) starting:-translate-x-full motion-reduce:transition-none"
              : "sticky top-3 z-20 my-3 ml-3 h-[calc(100dvh-var(--space-6))]",
          )}
        >
          <div className="flex items-center gap-0.5">
            <div className="min-w-0 flex-1">{switcher}</div>
            {search}
            <IconButton
              ref={hide}
              label="Hide the panel"
              icon={glyphs.sidebar}
              onClick={press(false)}
            />
          </div>
          {places && <div className="pt-2">{places}</div>}
          {/* What is long scrolls between the places and the account, and fades as it ends. */}
          <div className="as-side-lists flex min-h-0 flex-1 flex-col">{lists}</div>
          <div className="flex">{account}</div>
        </Panel>
      )}
      <div className="flex min-h-dvh min-w-0 flex-col" inert={covers}>
        {pill && !taken && (
          <header data-frame-header="" className={OWN_ROW}>
            <div className={cn(CAPSULE, "gap-0.5")}>{pill}</div>
          </header>
        )}
        {phone && bar && !taken && (
          <header data-frame-header="" className={cn(OWN_ROW, "justify-between")}>
            {PARTS.map((part) => (
              // An empty place still holds its side, so the middle stays in the middle.
              <div key={part} className={CAPSULE}>
                {bar[part]}
              </div>
            ))}
          </header>
        )}
        <main
          id="main"
          tabIndex={-1}
          // One rhythm (portalr ADR-0085): 24px between a page's parts on a phone, 32px from 1024.
          className="flex min-w-0 flex-1 flex-col gap-6 px-4 py-6 outline-none sm:px-6 lg:gap-8 lg:px-8"
        >
          <FrameTop value={top}>{children}</FrameTop>
        </main>
        {phone && tabs && (
          <div
            data-tab-bar=""
            className="as-glass-thick sticky bottom-[calc(var(--space-2)+env(safe-area-inset-bottom))] z-20 mx-3 flex rounded-full p-1"
          >
            {tabs}
          </div>
        )}
      </div>
    </div>
  );
}
