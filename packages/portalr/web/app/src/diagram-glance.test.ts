/** A diagram at a glance (portalr ADR-0110): its elements' outlines, and the box they fill. */

import { expect, test } from "vitest";
import { diagram } from "./diagram";

const glance = (elements: unknown) => diagram.glance?.({ name: "Stack", elements });
const box = { x: 10, y: 20, width: 40, height: 30 };

test("each element is drawn as its shape, where it stands", () => {
  expect(glance({ a: { type: "rectangle", ...box } })).toEqual({
    path: "M10 20h40v30h-40z",
    box: "10 20 40 30",
  });
  expect(glance({ a: { type: "ellipse", ...box } })).toMatchObject({
    path: "M10 35a20 15 0 1 0 40 0a20 15 0 1 0 -40 0",
  });
  expect(glance({ a: { type: "diamond", ...box } })).toMatchObject({
    path: "M30 20l20 15 -20 15 -20 -15z",
  });
  // Words are a line, and a kind of shape not known here a box.
  expect(glance({ a: { type: "text", ...box } })).toMatchObject({ path: "M10 35h40" });
  expect(glance({ a: { type: "embeddable", ...box } })).toMatchObject({
    path: "M10 20h40v30h-40z",
  });
});

test("a line goes through its points, which the box holds whichever way they run", () => {
  const arrow = { type: "arrow", x: 100, y: 50, width: 60, height: 20 };
  expect(
    glance({
      a: {
        ...arrow,
        points: [
          [0, 0],
          [-60, 20],
        ],
      },
    }),
  ).toEqual({
    path: "M100 50L40 70",
    box: "40 50 60 20",
  });
  expect(glance({ a: { ...arrow, points: [[0, 0], ["x", 1], null] } })).toBeNull();
  expect(glance({ a: arrow })).toBeNull();
});

test("what is deleted, or isn't an element, isn't drawn", () => {
  const kept = { type: "rectangle", ...box };
  expect(
    glance({
      kept,
      gone: { ...kept, x: 900, isDeleted: true },
      odd: { ...kept, x: "far" },
      far: { ...kept, x: Number.POSITIVE_INFINITY },
      none: null,
    }),
  ).toEqual({ path: "M10 20h40v30h-40z", box: "10 20 40 30" });
  expect(glance({})).toBeNull();
  expect(glance(undefined)).toBeNull();
  expect(glance("elements")).toBeNull();
});

test("a drawing of many long strokes is thinned to what a card can show", () => {
  const stroke = (row: number) => ({
    type: "freedraw",
    x: 0,
    y: row,
    width: 1_999,
    height: 1,
    points: Array.from({ length: 2_000 }, (_, at) => [at, at % 2]),
  });
  const strokes = Array.from({ length: 200 }, (_, row) => [`s${row}`, stroke(row)] as const);
  const seen = glance(Object.fromEntries(strokes));
  const { path, box } = seen as { path: string; box: string };
  expect(path.length).toBeLessThan(60_000);
  // Each still runs from its first point to its last.
  expect(path.match(/M/g)).toHaveLength(200);
  expect(path.startsWith("M0 0L")).toBe(true);
  expect(box).toBe("0 0 1999 200");
});
