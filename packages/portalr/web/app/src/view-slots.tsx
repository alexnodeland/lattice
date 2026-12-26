/**
 * Where a native file's controls put what belongs in its view (portalr ADR-0055): the box its
 * preview is drawn in, which turns into the editor and back, and the place above it for what starts
 * an edit. Each is null until it is drawn.
 */

import { createContext } from "react";

export interface ViewSlots {
  /** The box the preview is drawn in, which the editor takes while it is open. */
  readonly viewport: HTMLElement | null;
  /** Where what starts an edit goes, beside the preview's own views. */
  readonly toggle: HTMLElement | null;
}

export const ViewSlotsContext = createContext<ViewSlots>({ viewport: null, toggle: null });
