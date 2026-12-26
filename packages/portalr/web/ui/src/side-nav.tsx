import { mergeProps } from "@base-ui/react/merge-props";
import { useRender } from "@base-ui/react/use-render";
import { Children, type ComponentProps, type ReactElement, type ReactNode, useId } from "react";
import { cn } from "./cn";
import { Heading } from "./heading";
import { Icon } from "./icon";
import type { Glyph } from "./icons";
import { FEEDBACK, RING } from "./states";

/** The areas of a workspace, as a list of links, the current one marked. */
export function SideNav({ label, children }: { label: string; children: ReactNode }) {
  return (
    <nav aria-label={label}>
      <ul className="flex flex-col gap-0.5">{children}</ul>
    </nav>
  );
}

/**
 * Areas that belong together, under a quiet heading of their own, as the app's panel heads a
 * `SideList` (portalr ADR-0114). A group of areas the reader has none of isn't there.
 */
export function NavGroup({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  if (Children.toArray(children).length === 0) {
    return null;
  }
  return (
    <li className="flex flex-col gap-1 pt-3">
      <Heading level={2} look="note" id={id} className="ps-(--nav-pad-x)">
        {label}
      </Heading>
      <ul aria-labelledby={id} className="flex flex-col gap-0.5">
        {children}
      </ul>
    </li>
  );
}

/** How many wait, on the fill: said in the link's own name, so hidden here. */
export function Count({ className, children }: { className?: string; children: number }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "ms-auto grid h-5 min-w-5 shrink-0 place-items-center rounded-full bg-fill px-1.5 font-semibold text-on-accent text-xs tabular-nums forced-colors:border",
        className,
      )}
    >
      {children}
    </span>
  );
}

type NavLinkProps = Omit<ComponentProps<"a">, "className" | "children"> & {
  /** What to render as the link, such as the router's own, which marks the current page. */
  render?: ReactElement;
  /** The area's icon, beside its word. */
  icon?: Glyph;
  /** How many wait for the reader there, said as such. */
  count?: number;
  children: string;
};

/**
 * One area: its icon, its word, and how many wait there. `aria-current="page"` marks the area
 * shown, and `aria-current="true"` the area a page inside it belongs to: raised off the glass and
 * in the heavier weight, where the others are plain (portalr ADR-0105); its count on the fill, as
 * what waits is the one thing in the panel to act on. Under forced colours, where fills go, the
 * current one keeps an inset outline in the system's highlight, as a selected tab keeps its
 * border; focused, the ring goes back outside.
 */
export function NavLink({ render, icon, count, children, ...props }: NavLinkProps) {
  const link = useRender({
    defaultTagName: "a",
    render,
    props: mergeProps<"a">(
      {
        "aria-label": count ? `${children} ${count} waiting for you` : undefined,
        className: cn(
          RING,
          FEEDBACK,
          "flex items-center gap-2.5 rounded-(--nav-radius) px-(--nav-pad-x) py-(--nav-pad-y) font-medium text-fg text-sm hover:bg-wash aria-[current]:bg-raised aria-[current]:font-semibold aria-[current]:shadow-(--card-shadow) forced-colors:aria-[current]:outline-solid forced-colors:aria-[current]:outline-(length:--focus-width) forced-colors:aria-[current]:-outline-offset-(--focus-width) forced-colors:aria-[current]:outline-system-highlight forced-colors:aria-[current]:focus-visible:outline-offset-(--focus-offset) forced-colors:aria-[current]:focus-visible:outline-focus",
        ),
        children: (
          <>
            {icon && <Icon icon={icon} />}
            {/* A space, so the name said contains the words shown (Voice Control). */}
            {children}
            {count ? (
              <>
                {" "}
                <Count>{count}</Count>
              </>
            ) : null}
          </>
        ),
      },
      props,
    ),
  });
  return <li>{link}</li>;
}
