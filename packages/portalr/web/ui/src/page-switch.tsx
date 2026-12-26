import { mergeProps } from "@base-ui/react/merge-props";
import { useRender } from "@base-ui/react/use-render";
import type { ComponentProps, ReactElement, ReactNode } from "react";
import { cn } from "./cn";
import { OneLine, PART, TRACK } from "./segmented-filter";
import { FEEDBACK, RING } from "./states";

/**
 * A few pages that belong together, side by side at the top of each (portalr ADR-0113), such as
 * the automations and their runs. It looks as a `SegmentedFilter` does, and each part is a link
 * with an address of its own, so the browser's back button and a copied link keep which is open. It
 * stays on one line, which scrolls sideways where a phone hasn't room for every part.
 */
export function PageSwitch({ label, children }: { label: string; children: ReactNode }) {
  return (
    <nav aria-label={label}>
      <OneLine chosen='[aria-current="page"]'>
        <ul className={cn(TRACK, "shrink-0")}>{children}</ul>
      </OneLine>
    </nav>
  );
}

/** One of a `PageSwitch`'s pages: the one open has `aria-current="page"`, as a router's link sets. */
export function PageSwitchLink({
  render,
  ...props
}: Omit<ComponentProps<"a">, "className"> & {
  /** What to render as the link, such as the router's own. */
  render?: ReactElement;
}) {
  const link = useRender({
    defaultTagName: "a",
    render,
    props: mergeProps<"a">(
      {
        className: cn(
          PART,
          "text-sm hover:text-fg aria-[current=page]:bg-raised aria-[current=page]:font-semibold aria-[current=page]:text-fg aria-[current=page]:shadow-(--card-shadow)",
          RING,
          FEEDBACK,
        ),
      },
      props,
    ),
  });
  return <li className="contents">{link}</li>;
}
