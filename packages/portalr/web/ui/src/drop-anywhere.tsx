/**
 * Files dropped anywhere on a page (portalr ADR-0110): while some are dragged over the window, it
 * says what dropping them does, over everything, and takes them. Dropping is never the only way
 * to give a file: the page has a button for it too. What handles a drop itself keeps it.
 */

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./icon";
import { glyphs } from "./icons";

/**
 * How long a drag may be silent before it is taken to be over. A browser says where a drag is
 * several times a second, still or moving, but not always that it ended: it may be let go outside
 * the window, or what it was over may be taken away.
 */
const SILENT = 1_000;

/** Whether a drag left by the window's edge, rather than from one element to another. */
const atTheEdge = ({ clientX, clientY }: DragEvent) =>
  clientX <= 0 || clientY <= 0 || clientX >= innerWidth || clientY >= innerHeight;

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
    let silence: ReturnType<typeof setTimeout> | undefined;
    const end = () => {
      clearTimeout(silence);
      setOver(false);
    };
    const going = () => {
      clearTimeout(silence);
      silence = setTimeout(end, SILENT);
      setOver(true);
    };
    const stop = new AbortController();
    const on = (
      type: "dragenter" | "dragover" | "dragleave" | "drop",
      act: (e: DragEvent) => void,
    ) => addEventListener(type, (event) => carries(event) && act(event), { signal: stop.signal });
    on("dragenter", going);
    on("dragleave", (event) => atTheEdge(event) && end());
    on("dragover", (event) => {
      // Without this the browser takes the file itself, and leaves the page for it.
      event.preventDefault();
      going();
    });
    on("drop", (event) => {
      const taken = event.defaultPrevented;
      event.preventDefault();
      end();
      if (!taken) {
        for (const file of event.dataTransfer?.files ?? []) {
          give.current(file);
        }
      }
    });
    return () => {
      clearTimeout(silence);
      stop.abort();
    };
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
