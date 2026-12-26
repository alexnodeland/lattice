import { useRender } from "@base-ui/react/use-render";
import type { ReactElement, ReactNode } from "react";
import { cn } from "./cn";
import { Icon } from "./icon";
import type { Glyph } from "./icons";
import { Count } from "./side-nav";
import { FEEDBACK, RING } from "./states";

/**
 * A phone's places, along the window's foot (portalr ADR-0105), sharing the bar `SideShell` draws
 * them on, each with the room its word needs.
 */
export function PlaceTabs({ label, children }: { label: string; children: ReactNode }) {
  return (
    <nav aria-label={label} className="flex min-w-0 flex-1">
      {children}
    </nav>
  );
}

/**
 * One place: its glyph over its word, the current one, which `aria-current` marks, on the wash in
 * the working colour; with how many wait there, said in its name and shown at its glyph's corner.
 */
export function PlaceTab({
  render,
  icon,
  count,
  children,
}: {
  render: ReactElement;
  icon: Glyph;
  count?: number;
  children: string;
}) {
  return useRender({
    defaultTagName: "a",
    render,
    props: {
      "aria-label": count ? `${children} ${count} waiting for you` : undefined,
      className: cn(
        "relative flex min-h-12 min-w-11 flex-auto flex-col items-center justify-center gap-0.5 rounded-full font-medium text-fg text-xs aria-[current]:bg-wash aria-[current]:text-accent forced-colors:aria-[current]:outline-solid forced-colors:aria-[current]:outline-(length:--focus-width) forced-colors:aria-[current]:-outline-offset-(--focus-width) forced-colors:aria-[current]:outline-system-highlight",
        RING,
        FEEDBACK,
      ),
      children: (
        <>
          <Icon icon={icon} className="size-5" />
          <span className="max-w-full truncate">{children}</span>{" "}
          {count ? (
            <Count className="absolute start-1/2 top-0.5 ms-1.5 h-4 min-w-4 px-1">{count}</Count>
          ) : null}
        </>
      ),
    },
  });
}
