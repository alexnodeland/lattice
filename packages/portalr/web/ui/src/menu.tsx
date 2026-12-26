import { Menu as BaseMenu } from "@base-ui/react/menu";
import { type ReactElement, type Ref, useState } from "react";
import { Icon } from "./icon";
import { IconButton } from "./icon-button";
import type { Glyph } from "./icons";
import { glyphs } from "./icons";
import { SheetHandle, sheetPopup, sheetPositioner, useSheet } from "./sheet";
import { FEEDBACK, REVEAL_ON_ROW } from "./states";

/**
 * A menu of actions, and the look the kit's menus share: Base UI's Menu, on the surface. The item the keyboard or the
 * pointer is on is washed, in the working colour, and ringed in the focus colour, which stands 3:1
 * or more from the surface where the wash alone would not.
 */

/** The surface everything that floats over the page shares: a menu, a select's list of choices, and a chart's tooltip. */
export const popover =
  "as-glass-thick rounded-(--popover-radius) text-fg text-sm [--lift:var(--popover-shadow)]";

export const popup = `${popover} min-w-56 p-(--popover-pad) outline-none transition-[opacity,scale] duration-(--popover-duration) data-ending-style:scale-(--popover-enter-scale) data-starting-style:scale-(--popover-enter-scale) data-ending-style:opacity-0 data-starting-style:opacity-0 motion-reduce:transition-none`;

export const groupLabel = "px-(--popover-item-pad-x) pt-1.5 pb-1 font-semibold text-muted text-xs";

export const item = `flex cursor-default items-center justify-between gap-3 rounded-(--popover-item-radius) px-(--popover-item-pad-x) py-(--popover-item-pad-y) outline-none data-highlighted:bg-wash data-highlighted:text-accent data-highlighted:ring-(length:--focus-width) data-highlighted:ring-focus data-highlighted:ring-inset data-disabled:cursor-not-allowed data-disabled:text-muted ${FEEDBACK}`;

export const separator = "my-1.5 h-px bg-line";

/** One of a menu's actions. */
export interface MenuItem {
  readonly label: string;
  readonly onSelect: () => void;
  /** Whether it can't be chosen now, such as while it is being done. */
  readonly disabled?: boolean;
  /**
   * A state the item holds, shown as a check when it is on: choosing it asks for the other state.
   * Without it, the item is a plain action.
   */
  readonly checked?: boolean;
}

/**
 * An icon button named `label` that opens a menu of actions: the overflow of a row of actions
 * (portalr ADR-0085); or a button of the caller's own, `trigger`, such as a page's title
 * (ADR-0108), which its words name. `triggerRef` names the button, for focus to return to.
 */
export function Menu({
  label,
  icon,
  trigger,
  className,
  align = "end",
  items,
  triggerRef,
  open,
  onOpenChange,
}: (
  | { label: string; icon: Glyph; trigger?: never; className?: string }
  | { trigger: ReactElement; label?: never; icon?: never; className?: never }
) & {
  /** Which edge of the button the menu lines up with: `start` for one at the start of a row. */
  align?: "start" | "end";
  items: readonly MenuItem[];
  triggerRef?: Ref<HTMLButtonElement>;
  /** Opened by the page, as by a long press, rather than by its button alone. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  // Open or not, known here as well, so the sheet's drag can close it (portalr ADR-0082).
  const [opened, setOpened] = useState(false);
  const shown = open ?? opened;
  const change = (next: boolean) => {
    setOpened(next);
    onOpenChange?.(next);
  };
  const asSheet = useSheet(shown, () => change(false));
  return (
    <BaseMenu.Root open={shown} onOpenChange={change}>
      <BaseMenu.Trigger
        ref={triggerRef}
        render={
          trigger ?? <IconButton label={label} icon={icon} {...(className && { className })} />
        }
      />
      <BaseMenu.Portal>
        <BaseMenu.Positioner
          sideOffset={trigger ? 12 : 4}
          align={align}
          className={`z-30 ${sheetPositioner}`}
        >
          <BaseMenu.Popup ref={asSheet} className={`${popup} ${sheetPopup}`}>
            <SheetHandle />
            {items.map((each) =>
              each.checked === undefined ? (
                <BaseMenu.Item
                  key={each.label}
                  className={item}
                  disabled={each.disabled ?? false}
                  onClick={each.onSelect}
                >
                  {each.label}
                </BaseMenu.Item>
              ) : (
                <BaseMenu.CheckboxItem
                  key={each.label}
                  className={item}
                  disabled={each.disabled ?? false}
                  checked={each.checked}
                  closeOnClick
                  onCheckedChange={each.onSelect}
                >
                  {each.label}
                  <BaseMenu.CheckboxItemIndicator keepMounted className="data-unchecked:invisible">
                    <Icon icon={glyphs.check} className="size-3.5" />
                  </BaseMenu.CheckboxItemIndicator>
                </BaseMenu.CheckboxItem>
              ),
            )}
          </BaseMenu.Popup>
        </BaseMenu.Positioner>
      </BaseMenu.Portal>
    </BaseMenu.Root>
  );
}

/**
 * The menu of a row in a list (portalr ADR-0108): a "…" button, named for what it is the menu of
 * ("Options for Kitchen plan"), that a mouse sees where the row is hovered or holds the focus, and
 * while its menu is open, and a finger always sees. It takes its room at all times, so nothing in
 * the row moves. The row it is in is a `group`, as `Row` and `SideItem` are.
 */
export function RowMenu({
  label,
  ...menu
}: {
  label: string;
  items: readonly MenuItem[];
  triggerRef?: Ref<HTMLButtonElement>;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  return <Menu {...menu} label={label} icon={glyphs.more} className={REVEAL_ON_ROW} />;
}
