import { createContext, type ReactNode, type Ref, useContext, useLayoutEffect } from "react";
import { Button } from "./button";
import { cn } from "./cn";
import { Icon } from "./icon";
import { glyphs } from "./icons";
import { Menu, type MenuItem } from "./menu";

/** A row at the top of the page, over what scrolls under it: a press between its parts goes through. */
export const FLOATS =
  "pointer-events-none sticky top-[calc(var(--space-2)+env(safe-area-inset-top))] z-20 flex min-h-[calc(var(--header-clearance)-var(--space-4))] flex-wrap items-center gap-2 px-3 *:pointer-events-auto";

/** One of the row's parts, on glass of its own; an empty one still holds its side, a button wide. */
export const CAPSULE =
  "as-glass-thick flex min-w-10 phone:min-w-13 items-center justify-center rounded-full p-1 empty:invisible";

/** What the frame hands the bar of the page in it. */
export const FrameTop = createContext<{
  /** What the frame floats at the row's start, once the page's bar has the row; none, elsewhere. */
  readonly start: ReactNode;
  /** Takes the row from the frame, until what it returns is called. */
  readonly take: () => () => void;
}>({ start: null, take: () => () => undefined });

/**
 * A page's own bar (portalr ADR-0108), in place of a page's header where what the page holds comes
 * first, as a chat's does: its title, which floats at the top over what scrolls, and what is done
 * with the page, at the end. The frame's own part of the row, the folded panel's pill or a phone's
 * way back, is at its start: the page takes it while its bar is shown, so a page still being read,
 * or one that failed, has the frame's.
 *
 * It is the first thing in the page: its margins take back the page's padding.
 */
export function PageBar({ children, end }: { children: ReactNode; end?: ReactNode }) {
  const { start, take } = useContext(FrameTop);
  useLayoutEffect(take, [take]);
  return (
    <div
      data-frame-header=""
      className={cn(
        FLOATS,
        "as-scroll-edge -mx-4 sm:-mx-6 lg:-mx-8 mt-[calc(var(--space-2)+env(safe-area-inset-top)-var(--space-6))]",
      )}
    >
      {start && <div className={cn(CAPSULE, "shrink-0 gap-0.5")}>{start}</div>}
      {/* On a phone the title is in the middle, between two sides as wide as each other. It is as
          wide as its words or the room there is; the row wraps only where neither fits, as with
          the text at twice its size. */}
      <div className={cn(CAPSULE, "min-w-0 max-w-fit grow basis-24 phone:mx-auto me-auto")}>
        {children}
      </div>
      {/* A place that something is put in later, and still empty, is as nothing there. */}
      <div className={cn(CAPSULE, "shrink-0 gap-0.5 has-[>:only-child:empty]:invisible")}>
        {end}
      </div>
    </div>
  );
}

/**
 * The page's one heading, in its bar: the title alone, or, where there is something to do with
 * what it names, the button that opens the menu of it. A title too long for the row is cut at its
 * end; a screen reader hears it whole, and a pointer resting on it sees it.
 */
export function BarTitle({
  title,
  id,
  items,
  triggerRef,
}: {
  title: string;
  /** The heading's id, for a region it names. */
  id?: string;
  items: readonly MenuItem[];
  /** The menu's button, for the focus to return to from what an item opened. */
  triggerRef?: Ref<HTMLButtonElement>;
}) {
  const words = "min-w-0 truncate";
  const room = "px-(--header-trigger-pad-x) py-(--header-trigger-pad-y)";
  return (
    <h1 id={id} className="flex min-w-0 font-semibold text-sm">
      {items.length === 0 ? (
        <span title={title} className={cn(words, room)}>
          {title}
        </span>
      ) : (
        <Menu
          items={items}
          align="start"
          {...(triggerRef && { triggerRef })}
          trigger={
            <Button
              variant="ghost"
              title={title}
              className={cn(
                "min-w-0 gap-1.5 rounded-full font-semibold data-popup-open:bg-wash phone:min-h-(--icon-button-size)",
                room,
              )}
            >
              <span className={words}>{title}</span>
              <Icon icon={glyphs.chevronDown} className="text-muted" />
            </Button>
          }
        />
      )}
    </h1>
  );
}
