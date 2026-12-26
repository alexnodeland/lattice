import { useRender } from "@base-ui/react/use-render";
import { type ReactElement, type ReactNode, useId } from "react";
import { cn } from "./cn";
import { Heading } from "./heading";
import { FEEDBACK, RING } from "./states";
import { StatusBadge } from "./status-badge";

/**
 * What a person keeps at hand in the panel, such as their chats (portalr ADR-0105): a quiet
 * heading with what makes a new one at its end, then each by its name alone, on one line. They are
 * names, so a session replay has an empty box in their place (portalr ADR-0077).
 */
export function SideList({
  label,
  action,
  children,
}: {
  label: string;
  /** What makes a new one, an icon link or button. */
  action?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} data-portalr-replay="block" className="flex flex-col pt-4">
      <div className="flex min-h-(--icon-button-size) items-center justify-between ps-(--nav-pad-x)">
        <Heading level={2} look="note" id={id}>
          {label}
        </Heading>
        {action}
      </div>
      <ul aria-labelledby={id} className="flex flex-col gap-0.5">
        {children}
      </ul>
    </section>
  );
}

/** What a mark at an item's end says, in words, for whoever doesn't see its shape. */
const MARKS = { waiting: "needs you", working: "working" } as const;

/**
 * One of the list, the router's link through `render`, which marks the current one: its name, cut
 * where it is longer than the line; heavier with `moved`, what has changed since the person read
 * it; and at its end a mark, a shape of the kit's statuses, where it waits for them or works.
 * With `rest`, it is not one of them but the way to the others, and quieter than they are.
 */
export function SideItem({
  render,
  mark,
  moved = false,
  rest = false,
  menu,
  children,
}: {
  render: ReactElement;
  /**
   * The item's own menu, a `RowMenu`, at its end and beside its link, not inside it: the name is
   * cut short of it, always, so nothing moves as it is shown (portalr ADR-0108).
   */
  menu?: ReactNode;
  mark?: keyof typeof MARKS | undefined;
  moved?: boolean;
  rest?: boolean;
  children: string;
}) {
  const said = [
    children,
    ...(moved ? ["changed since you read it"] : []),
    ...(mark ? [MARKS[mark]] : []),
  ];
  const link = useRender({
    defaultTagName: "a",
    render,
    props: {
      "aria-label": said.length > 1 ? said.join(", ") : undefined,
      className: cn(
        RING,
        FEEDBACK,
        "flex min-w-0 items-center gap-2 rounded-(--nav-radius) px-(--nav-pad-x) py-(--nav-pad-y) text-sm hover:bg-wash aria-[current]:bg-raised aria-[current]:shadow-(--card-shadow) forced-colors:aria-[current]:outline-solid forced-colors:aria-[current]:outline-(length:--focus-width) forced-colors:aria-[current]:-outline-offset-(--focus-width) forced-colors:aria-[current]:outline-system-highlight",
        moved && "font-semibold",
        menu && "pe-[calc(var(--icon-button-size)+0.125rem)]",
        rest ? "text-muted aria-[current]:text-fg" : "text-fg",
      ),
      children: (
        <>
          <span className="min-w-0 flex-1 truncate">{children}</span>
          {mark && <StatusBadge tone={mark}>{null}</StatusBadge>}
        </>
      ),
    },
  });
  return (
    <li className={menu ? "group relative" : undefined}>
      {link}
      {menu && <div className="absolute inset-y-0 end-0.5 flex items-center">{menu}</div>}
    </li>
  );
}
