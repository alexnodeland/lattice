import { useRender } from "@base-ui/react/use-render";
import type { ReactElement, ReactNode } from "react";
import { useUiName } from "./brand";
import { Lockup } from "./marks";
import { SkipLink } from "./skip-link";
import { RING } from "./states";

/**
 * The app's frame (portalr ADR-0087): one bar along the top of the window, which stays as the
 * page scrolls, and the page beneath it at the window's full width. The bar's start holds the
 * mark (from 1024 pixels: a phone's bar has none, ADR-0085) and the switcher, then the areas;
 * its end, the corner, holds the way to search, what waits for the reader and the account.
 * Narrower than 1024 pixels the areas are the first row of the page, in its flow, not pinned; on
 * a phone (`tabs`) they are a tab bar along the window's foot instead.
 * There is no drawer: everything the bar holds is on it at every width. A page with no areas,
 * or nothing to search, leaves `nav` or `search` out.
 */
export function AppShell({
  home,
  switcher,
  nav,
  search,
  waiting,
  tabs,
  account,
  children,
}: {
  /** The link home, such as the router's, that the mark renders as. */
  home: ReactElement;
  switcher: ReactNode;
  /** The areas, a `Tracks`; none, for a page that has no areas to go between. */
  nav?: ReactNode;
  /** The way to search, an icon button; none, where there is nothing to search. */
  search?: ReactNode;
  /** What waits for the reader, a link; none, where nothing does. */
  waiting?: ReactNode;
  /**
   * A phone's tab bar along the foot (portalr ADR-0087), such as the areas and the magnifier, in
   * place of the areas' row at the page's top; null on a page that is a task of its own, such as
   * a thread, whose foot is its composer and which has neither the bar nor the row on a phone.
   */
  tabs?: ReactNode;
  account: ReactNode;
  children: ReactNode;
}) {
  const name = useUiName("app");
  const mark = useRender({
    defaultTagName: "a",
    render: home,
    props: {
      "aria-label": name,
      className: `inline-flex shrink-0 rounded-(--header-trigger-radius) ${RING}`,
      children: <Lockup ui="app" mono />,
    },
  });
  return (
    <div className="flex min-h-dvh flex-col">
      <SkipLink />
      <header
        data-frame-header=""
        className="as-glass-thick sticky top-[calc(var(--space-2)+env(safe-area-inset-top))] z-20 mx-2 mt-[calc(var(--space-2)+env(safe-area-inset-top))] mb-2 flex h-[calc(var(--header-clearance)-var(--space-4))] items-center gap-2 rounded-full px-1 sm:ps-4 sm:pe-2"
      >
        <span className="me-2 max-lg:hidden">{mark}</span>
        <div className="flex min-w-0">{switcher}</div>
        {nav && <div className="ms-2 max-lg:hidden">{nav}</div>}
        <div className="ms-auto flex shrink-0 items-center gap-1">
          {search}
          {waiting}
          {account}
        </div>
      </header>
      <main
        id="main"
        tabIndex={-1}
        // One rhythm (portalr ADR-0085): 24px between a page's parts on a phone, 32px from 1024.
        className="flex min-w-0 flex-1 flex-col gap-6 px-4 py-6 outline-none sm:px-6 lg:gap-8 lg:px-8"
      >
        {nav && (
          <div className={tabs === undefined ? "lg:hidden" : "lg:hidden phone:hidden"}>{nav}</div>
        )}
        {children}
      </main>
      {tabs && (
        <div
          data-tab-bar=""
          className="as-glass-thick sticky bottom-[calc(var(--space-2)+env(safe-area-inset-bottom))] z-20 mx-3 hidden items-center gap-1 rounded-full p-1 phone:flex"
        >
          {tabs}
        </div>
      )}
    </div>
  );
}
