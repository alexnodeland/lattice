/** The window of whole days Usage, Adoption and Feedback are of (portalr ADR-0027, ADR-0114). */

import { SegmentedFilter } from "@portalr/ui";
import { useSyncExternalStore } from "react";
import { OnTitle } from "./title-line";
import { type Days, WINDOWS } from "./window";

/** From here up a title has room beside it for a switch of three: Tailwind's `sm`. */
const ROOM = "(width >= 40rem)";

function watchRoom(changed: () => void) {
  const list = matchMedia(ROOM);
  list.addEventListener("change", changed);
  return () => list.removeEventListener("change", changed);
}

/** The window of whole days a page is of, on its title's line, and beneath it on a narrow one. */
export function Period({ days, onDays }: { days: Days; onDays: (days: string) => void }) {
  const room = useSyncExternalStore(watchRoom, () => matchMedia(ROOM).matches);
  const filter = (
    <SegmentedFilter
      label="Window"
      segments={WINDOWS.map((each) => ({ value: String(each), label: `${each} days` }))}
      value={String(days)}
      onValueChange={onDays}
    />
  );
  return room ? <OnTitle>{filter}</OnTitle> : filter;
}
