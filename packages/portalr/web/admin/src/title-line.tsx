/**
 * A title's line (portalr ADR-0114): what acts on a page, or on a section of one, sits at the end
 * of the line its title is on, so the page opens on what is there and not on a row of buttons. The
 * title and what acts on it are often in different routes, as Access's title is over each of its
 * parts' own buttons, so the place is an element made once, which the title holds and an
 * `OnTitle` further down fills. `TitleLine` is the page's, in the frame, and a section with a
 * title of its own has its own. The frame loads this with the first page, so it takes from the kit
 * only what that page has already.
 */

import { PageHeader, SectionTitle } from "@portalr/ui";
import { createContext, type ReactNode, useContext, useState } from "react";
import { createPortal } from "react-dom";

/** The place at the end of the nearest title's line. */
const Place = createContext<HTMLElement | null>(null);

/** What one title's line covers: a page, or a section with a title of its own. */
export function TitleLine({ children }: { children: ReactNode }) {
  const [place] = useState(() => {
    const held = document.createElement("div");
    held.className = "contents";
    return held;
  });
  return <Place value={place}>{children}</Place>;
}

/** Where the place is on the line: moved here as its title appears. */
function Held() {
  const place = useContext(Place);
  return (
    <div
      ref={(node) => {
        if (node && place && place.parentNode !== node) {
          node.append(place);
        }
      }}
      className="contents"
    />
  );
}

/** A page's top, with the place for what acts on the page. */
export function Top({
  title,
  meta,
  focus = false,
}: {
  title: string;
  meta: string;
  /** Whether the title takes the focus as the page appears. */
  focus?: boolean;
}) {
  return <PageHeader title={title} meta={meta} actions={<Held />} focus={focus} />;
}

/** A section's title, with the place for what acts on the section. */
export function SectionTop({ id, children }: { id: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <SectionTitle id={id}>{children}</SectionTitle>
      <div className="flex shrink-0 items-center gap-2">
        <Held />
      </div>
    </div>
  );
}

/**
 * What acts on the page or the section, on its title's line; where there is no such line, here.
 * Under a `TitleLine` the title has to be a `Top` or a `SectionTop`: another holds no place.
 */
export function OnTitle({ children }: { children: ReactNode }) {
  const place = useContext(Place);
  return place ? createPortal(children, place) : children;
}
