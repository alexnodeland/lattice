/**
 * What a title has beside it while there is room, and beneath it on a narrow page (portalr
 * ADR-0114): a window of days, or the level a page is of, each wider than a button.
 */

import { type ReactNode, useSyncExternalStore } from "react";
import { OnTitle } from "./title-line";

/** From here up a title has room beside it for a switch of three: Tailwind's `sm`. */
const ROOM = "(width >= 40rem)";

function watchRoom(changed: () => void) {
  const list = matchMedia(ROOM);
  list.addEventListener("change", changed);
  return () => list.removeEventListener("change", changed);
}

/** `children` on the title's line, and beneath it on a narrow page. */
export function Beside({ children }: { children: ReactNode }) {
  const room = useSyncExternalStore(watchRoom, () => matchMedia(ROOM).matches);
  return room ? <OnTitle>{children}</OnTitle> : children;
}
