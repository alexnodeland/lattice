import { type ReactElement, type ReactNode, useId } from "react";
import { Card } from "./card";
import { Heading } from "./heading";
import { Icon } from "./icon";
import { glyphs } from "./icons";
import { Num } from "./num";
import { RowLink } from "./rows";
import { TYPE } from "./type";

/**
 * One figure, read on its own, as admin's Home shows each: an article of its title, its state
 * as a badge where it has one, the figure or why there's none, and a line about it. With a `link`,
 * the whole card opens the page that says more, as a row does, and a chevron says so. A card that
 * can't read says so, and the others read on. While it reads, it's busy.
 */
export function StatCard({
  title,
  link,
  figure,
  badge,
  busy = false,
  children,
  action,
}: {
  title: string;
  /** The page that says more, a router's link: its words are the card's title. */
  link?: ReactElement | undefined;
  /** The figure, or null while it's read or when there's none to show. */
  figure: ReactNode;
  /** The card's state, such as a `StatusBadge`, beside its title. */
  badge?: ReactNode;
  /** Whether it's being read. */
  busy?: boolean;
  /** What the figure is, or why there isn't one. */
  children?: ReactNode;
  /** What can be done about it, such as reading it again: its own target, above the card's. */
  action?: ReactNode;
}) {
  const heading = useId();
  return (
    <Card
      render={<article aria-labelledby={heading} aria-busy={busy} />}
      className="group relative flex h-full flex-col gap-1"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Heading id={heading} level={2} look="labelQuiet">
          {link ? <RowLink render={link}>{title}</RowLink> : title}
        </Heading>
        {(badge || link) && (
          <div className="flex items-center gap-2">
            {badge}
            {link && (
              <Icon
                icon={glyphs.chevronRight}
                className="text-muted group-has-[a:hover]:text-accent"
              />
            )}
          </div>
        )}
      </div>
      {figure !== null && (
        <p className={TYPE.figure}>{typeof figure === "string" ? <Num>{figure}</Num> : figure}</p>
      )}
      {children && <div className={TYPE.meta}>{children}</div>}
      {action && <div className="relative z-10 mt-auto self-start pt-2 text-sm">{action}</div>}
    </Card>
  );
}
