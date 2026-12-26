/**
 * Files dropped anywhere on a page (portalr ADR-0110): while some are dragged over the window, it
 * says what dropping them does, over everything, and takes them. Dropping is never the only way
 * to give a file: the page has a button for it too. What handles a drop itself keeps it.
 */

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./icon";
import { glyphs } from "./icons";

/** Whether a drag carries files, rather than words or a link of the page's own. */
const carries = (event: DragEvent) => event.dataTransfer?.types.includes("Files") ?? false;

export function DropAnywhere({
  label,
  onFile,
}: {
  /** What dropping them does, such as "Drop to upload". */
  label: string;
  /** Called with each file dropped, in turn. */
  onFile: (file: File) => void;
}) {
  const [over, setOver] = useState(false);
  const give = useRef(onFile);
  useEffect(() => {
    give.current = onFile;
  });
  useEffect(() => {
    // How deep the drag is: an element is entered before the one it was over is left.
    let depth = 0;
    const move = (by: number) => {
      depth = Math.max(0, depth + by);
      setOver(depth > 0);
    };
    const stop = new AbortController();
    const on = (
      type: "dragenter" | "dragover" | "dragleave" | "drop",
      act: (e: DragEvent) => void,
    ) => addEventListener(type, (event) => carries(event) && act(event), { signal: stop.signal });
    on("dragenter", () => move(1));
    on("dragleave", () => move(-1));
    // Without this the browser takes the file itself, and leaves the page for it.
    on("dragover", (event) => event.preventDefault());
    on("drop", (event) => {
      const taken = event.defaultPrevented;
      event.preventDefault();
      move(-depth);
      if (!taken) {
        for (const file of event.dataTransfer?.files ?? []) {
          give.current(file);
        }
      }
    });
    return () => stop.abort();
  }, []);
  return over
    ? createPortal(
        <div
          aria-hidden="true"
          className="pointer-events-none fixed inset-2 z-50 flex items-center justify-center gap-2 rounded-(--dialog-radius) border-2 border-accent border-dashed font-semibold text-fg text-lg as-glass-thick"
        >
          <Icon icon={glyphs.fileUp} className="size-6" />
          {label}
        </div>,
        document.body,
      )
    : null;
}
