/**
 * An Excalidraw diagram, `excalidraw_diagram` (lattice RFC-0006, portalr ADR-0072): a card with its
 * name, how many elements it holds, and its description, the text alternative, which is also what
 * its revisions are compared by; and a way to open it on the canvas, which loads the canvas add-on
 * then, and only then. The card is drawn with what the routes that show artifacts already load, so
 * neither they nor the first load carry more for it.
 */

import {
  AppHostContext,
  Button,
  capped,
  type Data,
  Disclosure,
  FailureAlert,
  type Glance,
  Reading,
  type Renderer,
  retry,
  ShownContext,
  useLoaded,
} from "@portalr/ui";
import { use, useId, useMemo, useRef, useState } from "react";
import { describe } from "./diagram-text";
import { fields } from "./native";

/** The canvas add-on, loaded the first time someone opens a canvas. */
const loadCanvas = () => import("./on-demand/canvas");

const nameOf = (data: Data) => (typeof data.name === "string" ? data.name : "");

/** The text alternative: what the agent reads of the diagram. */
const textOf = (data: Data) => describe(data.name, data.elements);

/** The elements a diagram shows: those not deleted. */
const live = (data: Data): readonly Readonly<Record<string, unknown>>[] =>
  Object.values(fields(data.elements))
    .map(fields)
    .filter((element) => element.type !== undefined && !element.isDeleted);

const isNumber = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);

/** A length or a place in a drawing, to a tenth: finer is more bytes than it shows. */
const near = (value: number) => Math.round(value * 10) / 10;

/** The most elements that a glance draws, and the most points of a line's that it goes through. */
const DRAWN = 200;
const THROUGH_AT_MOST = 24;

type Point = readonly [number, number];

/** The kinds of element drawn through points of their own, from where they start. */
const THROUGH = new Set<unknown>(["arrow", "line", "freedraw"]);

/** Some of a long line's points, evenly, with its first and last: a stroke may have thousands. */
function thinned(points: readonly unknown[]): readonly unknown[] {
  const last = points.length - 1;
  return last < THROUGH_AT_MOST
    ? points
    : Array.from(
        { length: THROUGH_AT_MOST },
        (_, at) => points[Math.round((at * last) / (THROUGH_AT_MOST - 1))],
      );
}

/** A line's points, where they stand in the drawing. */
const pointsOf = (points: unknown, x: number, y: number): readonly Point[] =>
  thinned(Array.isArray(points) ? points : []).flatMap((point) =>
    Array.isArray(point) && isNumber(point[0]) && isNumber(point[1])
      ? [[x + point[0], y + point[1]] as const]
      : [],
  );

/** A shape's outline as an SVG path: words are a line where they stand. */
function outline(type: unknown, x: number, y: number, width: number, height: number): string {
  const [w, h, across, down] = [near(width), near(height), near(width / 2), near(height / 2)];
  switch (type) {
    case "ellipse":
      return `M${near(x)} ${near(y + height / 2)}a${across} ${down} 0 1 0 ${w} 0a${across} ${down} 0 1 0 ${-w} 0`;
    case "diamond":
      return `M${near(x + width / 2)} ${near(y)}l${across} ${down} ${-across} ${down} ${-across} ${-down}z`;
    case "text":
      return `M${near(x)} ${near(y + height / 2)}h${w}`;
    default:
      return `M${near(x)} ${near(y)}h${w}v${h}h${-w}z`;
  }
}

/** A diagram at a glance: its elements' outlines as one path, and the box that they fill. */
function drawn(data: Data): Glance | null {
  let path = "";
  let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const { type, x, y, width = 0, height = 0, points } of live(data).slice(0, DRAWN)) {
    if (!(isNumber(x) && isNumber(y) && isNumber(width) && isNumber(height))) {
      continue;
    }
    const corners: readonly Point[] = THROUGH.has(type)
      ? pointsOf(points, x, y)
      : [
          [x, y],
          [x + width, y + height],
        ];
    if (corners.length < 2) {
      continue;
    }
    path += THROUGH.has(type)
      ? `M${corners.map((point) => point.map(near).join(" ")).join("L")}`
      : outline(type, x, y, width, height);
    for (const [across, down] of corners) {
      left = Math.min(left, across);
      top = Math.min(top, down);
      right = Math.max(right, across);
      bottom = Math.max(bottom, down);
    }
  }
  if (path === "") {
    return null;
  }
  return { path, box: [left, top, right - left, bottom - top].map(near).join(" ") };
}

/** The canvas, once its add-on has loaded; until then, or where it won't, why. */
function Opened({
  data,
  name,
  about,
  opener,
  onClose,
}: {
  data: Data;
  name: string;
  about: string;
  opener: React.RefObject<HTMLButtonElement | null>;
  onClose: () => void;
}) {
  const { module: canvas, failed, error } = useLoaded(loadCanvas);
  // Which diagram, at which version, its page shows: what the canvas edits.
  const shown = use(ShownContext);
  const apps = use(AppHostContext);
  if (failed) {
    return (
      <div className="flex flex-col items-start gap-2">
        <FailureAlert error={error} />
        <Button variant="secondary" size="sm" onClick={() => retry(loadCanvas)}>
          Try again
        </Button>
      </div>
    );
  }
  if (canvas === null) return <Reading>Loading the canvas…</Reading>;
  return (
    <canvas.CanvasDialog
      data={data}
      name={name}
      describedBy={about}
      finalFocus={opener}
      onClose={onClose}
      shown={shown}
      place={apps?.place ?? null}
    />
  );
}

function Card({ data }: { data: Data }) {
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const about = useId();
  const name = nameOf(data) || "Unnamed diagram";
  const count = live(data).length;
  const text = useMemo(() => textOf(data), [data]);
  return (
    <div className="flex flex-col gap-3">
      <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="font-semibold text-fg text-sm">{name}</span>
        <span className="text-muted text-sm">
          Diagram · {count} {count === 1 ? "element" : "elements"}
        </span>
      </p>
      <Disclosure summary="Text version">
        {/* A diagram's words are anyone's in the workspace: text here, never markup. */}
        <pre id={about} className="whitespace-pre-wrap break-words text-fg text-xs">
          {text}
        </pre>
      </Disclosure>
      <div>
        <Button
          ref={opener}
          variant="secondary"
          size="sm"
          aria-describedby={about}
          onClick={() => setOpen(true)}
        >
          Open canvas
        </Button>
      </div>
      {open && (
        <Opened
          data={data}
          name={name}
          about={about}
          opener={opener}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
}

/**
 * The renderer for `excalidraw_diagram`: the card, titled by its name, its changes read from its
 * description, line by line.
 */
export const diagram: Renderer = {
  render: (data) => <Card data={data} />,
  text: textOf,
  parts: (data) => [{ name: "description", text: textOf(data), diff: "lines", language: "text" }],
  title: (data) => capped(nameOf(data)),
  glance: drawn,
  diff: "lines",
  inline: true,
};
