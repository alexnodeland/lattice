/** The window of whole days Usage, Adoption and Feedback are of (portalr ADR-0027, ADR-0114). */

import { SegmentedFilter } from "@portalr/ui";
import { Beside } from "./beside";
import { type Days, WINDOWS } from "./window";

/** The window of whole days a page is of, on its title's line, and beneath it on a narrow one. */
export function Period({ days, onDays }: { days: Days; onDays: (days: string) => void }) {
  return (
    <Beside>
      <SegmentedFilter
        label="Window"
        segments={WINDOWS.map((each) => ({ value: String(each), label: `${each} days` }))}
        value={String(days)}
        onValueChange={onDays}
      />
    </Beside>
  );
}
