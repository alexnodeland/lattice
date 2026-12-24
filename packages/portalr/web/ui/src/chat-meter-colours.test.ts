import { expect, test } from "vitest";
import { contrast, type Deficiency, distance, token } from "./test/colours";

/**
 * The chat's meter (portalr ADR-0098) draws "room left" in the working colour and "nearly full"
 * in the warning colour, which the app's classes name `bg-accent` and `bg-status-warn`. Run in
 * each scheme, this holds that each fill shows against the surface the menu sits on, and that the
 * two stay apart for a reader with no red, no green or no blue cones, where the words and the
 * mark at 80% say the rest.
 */

test("each fill stands 3:1 or more from the menu's surface, and from the bar's own track", () => {
  for (const fill of ["accent", "status-warn"]) {
    expect(contrast(token(fill), token("surface"))).toBeGreaterThanOrEqual(3);
    expect(contrast(token(fill), token("paper"))).toBeGreaterThanOrEqual(3);
  }
});

test("room left and nearly full are 20 or more apart to every deficiency, as a red and a green are not", () => {
  for (const deficiency of [undefined, "protanopia", "deuteranopia", "tritanopia"] as (
    | Deficiency
    | undefined
  )[]) {
    expect(distance(token("accent"), token("status-warn"), deficiency)).toBeGreaterThanOrEqual(20);
  }
});
