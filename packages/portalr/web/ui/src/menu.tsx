import { Menu as BaseMenu } from "@base-ui/react/menu";
import { type ReactNode, type Ref, useState } from "react";
import { Icon } from "./icon";
import { IconButton } from "./icon-button";
import type { Glyph } from "./icons";
import { glyphs } from "./icons";
import { SheetHandle, sheetPopup, sheetPositioner, useSheet } from "./sheet";
import { FEEDBACK } from "./states";

/**
 * A menu of actions, and the look the kit's menus share: Base UI's Menu, on the surface. The item the keyboard or the
 * pointer is on is washed, in the working colour, and ringed in the focus colour, which stands 3:1
 * or more from the surface where the wash alone would not.
 */

/** The surface everything that floats over the page shares: a menu, a select's list of choices, and a chart's tooltip. */
export const popover =
  "rounded-(--popover-radius) border border-edge bg-surface text-fg text-sm shadow-(--popover-shadow)";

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
 * An icon button named `label` that opens a menu of actions: the overflow of a row of actions or
 * of a page's title (portalr ADR-0085). `triggerRef` names the button, for focus to return to.
 */
export function Menu({
  label,
  icon,
  items,
  triggerRef,
  open,
  onOpenChange,
  note,
  describedBy,
}: {
  label: string;
  icon: Glyph;
  items: readonly MenuItem[];
  triggerRef?: Ref<HTMLButtonElement>;
  /** Opened by the page, as by a long press, rather than by its button alone. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /**
   * What the menu says above its actions, which isn't an action: plain text, since a `menu` owns
   * its items and nothing else, and nothing is arrowed to in it.
   */
  note?: ReactNode;
  /** The id of what in `note` describes the menu, so that opening it announces it. */
  describedBy?: string;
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
      <BaseMenu.Trigger ref={triggerRef} render={<IconButton label={label} icon={icon} />} />
      <BaseMenu.Portal>
        <BaseMenu.Positioner sideOffset={4} align="end" className={`z-30 ${sheetPositioner}`}>
          <BaseMenu.Popup
            ref={asSheet}
            className={`${popup} ${sheetPopup}`}
            aria-describedby={describedBy}
          >
            <SheetHandle />
            {note && (
              <>
                <div className="max-w-72 phone:max-w-none px-(--popover-item-pad-x) py-(--popover-item-pad-y)">
                  {note}
                </div>
                <BaseMenu.Separator className={separator} />
              </>
            )}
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
