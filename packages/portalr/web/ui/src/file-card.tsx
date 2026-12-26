/**
 * A workspace's files as cards (portalr ADR-0110): each a small picture of what the file holds,
 * its name, which is the card's one link, and a line about it. The picture is drawn from data (a
 * `Glance`) or is the file's first page: it is there for the eye, so it is `inert`, and it runs,
 * links and loads nothing of the file's.
 */

import type { ReactNode, Ref } from "react";
import type { Glance } from "./artifacts";
import { cn } from "./cn";
import { Icon } from "./icon";
import type { Glyph } from "./icons";

/** The cards, side by side as the width allows, named for what they are. */
export function FileCards({ label, children }: { label: string; children: ReactNode }) {
  return (
    <ul aria-label={label} className="as-card-grid">
      {children}
    </ul>
  );
}

/** What a file holds, on the sheet its card shows the top of. */
function Sheet({ glance }: { glance: Glance }) {
  if ("lines" in glance) {
    // One line, as what an app is for, is read larger: the sheet is all its own.
    return (
      <p
        className={cn(
          "whitespace-pre-line break-words",
          glance.lines.length === 1 && "text-fg text-sm",
        )}
      >
        {glance.lines.join("\n")}
      </p>
    );
  }
  if ("asks" in glance) {
    return (
      <ul className="flex flex-col gap-2">
        {glance.asks.map((ask) => (
          <li key={ask} className="flex flex-col gap-1">
            <span className="truncate">{ask}</span>
            <span className="h-5 rounded-(--control-radius) border border-line" />
          </li>
        ))}
      </ul>
    );
  }
  if ("figures" in glance) {
    return (
      <ul className="flex flex-wrap gap-x-6 gap-y-2">
        {glance.figures.map(({ label, value }) => (
          <li key={label} className="flex max-w-full flex-col">
            <span className="truncate font-semibold text-base text-fg tabular-nums">{value}</span>
            <span className="truncate">{label}</span>
          </li>
        ))}
      </ul>
    );
  }
  return (
    <svg
      viewBox={glance.box}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="size-full overflow-visible"
      aria-hidden="true"
    >
      <path d={glance.path} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/**
 * One file: its picture, its name, a `RowLink`, whose target is the whole card, and what is said
 * about it. With no picture, its kind's icon stands in its place.
 */
export function FileCard({
  name,
  meta,
  icon,
  glance,
  page,
  ref,
}: {
  name: ReactNode;
  meta: ReactNode;
  /** Its kind's icon, beside what is said about it. */
  icon: Glyph;
  glance: Glance | null;
  /** Its first page's image, or null while it is read; left out where it has none. */
  page?: string | null | undefined;
  ref?: Ref<HTMLLIElement>;
}) {
  // A drawing is seen whole; a text or a page goes on past the card's edge.
  const whole = glance !== null && "path" in glance;
  return (
    <li
      ref={ref}
      className="group relative flex min-w-0 flex-col overflow-hidden rounded-(--card-radius) as-card"
    >
      <div inert className="flex aspect-4/3 justify-center overflow-hidden bg-subtle px-4 pt-4">
        {page ? (
          <img
            src={page}
            alt=""
            decoding="async"
            className="w-full self-start rounded-t-(--radius-2) shadow-(--card-shadow)"
          />
        ) : page === null || glance !== null ? (
          <div
            className={cn(
              "w-full overflow-hidden rounded-t-(--radius-2) bg-surface p-3 text-muted text-xs shadow-(--card-shadow)",
              whole && "mb-4 rounded-b-(--radius-2)",
            )}
          >
            {page !== null && glance !== null && <Sheet glance={glance} />}
          </div>
        ) : (
          <Icon icon={icon} className="mb-4 size-8 self-center text-muted" />
        )}
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1 border-line border-t p-3 text-sm">
        <div className="line-clamp-2 break-words">{name}</div>
        <div className="flex min-w-0 items-start gap-1.5 text-muted text-xs">
          <Icon icon={icon} />
          <div className="min-w-0 flex-1 break-words">{meta}</div>
        </div>
      </div>
    </li>
  );
}
