/**
 * How each of Home's cards reads: on its own, so one that is out or failed holds no other. While
 * it reads, it says so and is busy; a read refused because the reader may not hides the card;
 * any other failure says so on the card, with a shape and a word, and a way to read it again. A
 * card opens the page that says more, where the reader has it on the rail (portalr ADR-0114).
 */

import { Refused } from "@portalr/client";
import { Button, focusPageHeading, StatCard, StatusBadge } from "@portalr/ui";
import { useQueryErrorResetBoundary } from "@tanstack/react-query";
import { CatchBoundary, type ErrorComponentProps } from "@tanstack/react-router";
import { type ReactElement, type ReactNode, Suspense } from "react";
import type { Said } from "./home";

/** What a card is about, and the page that says more, where the reader may open it. */
interface Titled {
  readonly title: string;
  readonly link?: ReactElement | undefined;
}

/** A card's words, figure and badge, as `home.ts` derived them. */
export function SaidCard({
  title,
  link,
  said,
  action,
}: Titled & { said: Said; action?: ReactNode }) {
  return (
    <StatCard
      title={title}
      link={link}
      action={action}
      // A card with no figure keeps the figure's line, a dash, so a row's cards line up (portalr ADR-0085).
      figure={said.figure ?? "—"}
      badge={said.badge && <StatusBadge tone={said.badge.tone}>{said.badge.word}</StatusBadge>}
    >
      {said.line}
      {said.note && <small className="mt-1 block text-muted text-xs">{said.note}</small>}
    </StatCard>
  );
}

/** A card whose read failed: it says so, and is read again when asked. */
function Failed({ title, link, reset }: Titled & Pick<ErrorComponentProps, "reset">) {
  const queries = useQueryErrorResetBoundary();
  return (
    <SaidCard
      title={title}
      link={link}
      said={{
        figure: null,
        line: "This couldn't be read.",
        badge: { tone: "failed", word: "Failed" },
      }}
      action={
        <Button
          variant="secondary"
          size="sm"
          onClick={() => {
            queries.reset();
            reset();
            // The button goes as the card is read again, and the focus with it.
            requestAnimationFrame(focusPageHeading);
          }}
        >
          Try again<span className="sr-only"> to read {title}</span>
        </Button>
      }
    />
  );
}

/** One card's read, guarded: `children` reads with suspense. */
export function Guarded({ title, link, children }: Titled & { children: ReactNode }) {
  return (
    <CatchBoundary
      getResetKey={() => title}
      errorComponent={({ error, reset }) =>
        error instanceof Refused && error.status === 403 ? null : (
          <Failed title={title} link={link} reset={reset} />
        )
      }
    >
      <Suspense
        fallback={
          <StatCard title={title} link={link} figure={null} busy>
            Reading…
          </StatCard>
        }
      >
        {children}
      </Suspense>
    </CatchBoundary>
  );
}
