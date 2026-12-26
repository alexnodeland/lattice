/**
 * A tracker, adapted from Tremor's Tracker (Apache-2.0; see NOTICE): a row of blocks, one for
 * each day, say, each in the mark of its level, such as a day's spend against its share of a
 * budget. A block's height is its level, so it is read without a colour. One that is over is in the
 * kit's orange for what is bad, and hatched whatever the mode; the rest are in the first of a
 * chart's inks (portalr ADR-0114). Each level is named in a legend, each block in a title, and the figures are
 * a table beneath, for those who read them rather than look.
 */

import { useId } from "react";
import { Legend } from "./chart-theme";
import { cn } from "./cn";
import { Disclosure } from "./disclosure";
import { type Column, ItemTable } from "./item-table";

/** One of a tracker's levels: its key, and its name, as the legend and the table give it. */
export interface Level {
  readonly key: string;
  readonly name: string;
}

/** One block of a tracker: its key, its name, such as its day, its level's place, and its figure. */
export interface Block {
  readonly key: string;
  readonly name: string;
  readonly level: number;
  readonly figure: string;
}

/**
 * The levels' marks, the least first: a line at the foot, half the height, most of it, and, over,
 * all of it, hatched. Under forced colours, where a ground goes, each keeps its own, in the system's.
 */
const MARKS = [
  "h-0.5 bg-edge",
  "h-1/2 bg-(--chart-1)",
  "h-3/4 bg-(--chart-1)",
  "h-full bg-bad as-hatched",
] as const;

/** A level's mark, by its place: past the last, the least's. */
const mark = (level: number) =>
  cn(
    "w-full rounded-xs forced-color-adjust-none forced-colors:bg-system-text",
    MARKS[level] ?? MARKS[0],
  );

/** A tracker: its blocks in a row, its levels named in a legend, and its figures as a table. */
export function Tracker({
  label,
  levels,
  blocks,
  index,
  figure,
}: {
  label: string;
  /** The levels, the least first: as many as the tracker has marks for, four. */
  levels: readonly Level[];
  blocks: readonly Block[];
  /** What the blocks are, as the table's first column names them, such as "Day (UTC)". */
  index: string;
  /** What each block's figure is, as the table names it, such as "Spend". */
  figure: string;
}) {
  const caption = useId();
  const columns: [Column<Block>, ...Column<Block>[]] = [
    { key: "name", label: index, cell: (block) => block.name },
    { key: "figure", label: figure, cell: (block) => block.figure },
    { key: "level", label: "Level", cell: (block) => levels[block.level]?.name ?? "–" },
  ];
  return (
    <figure aria-labelledby={caption} className="flex flex-col gap-2">
      <figcaption id={caption} className="font-semibold text-fg text-sm">
        {label}
      </figcaption>
      <Legend
        entries={levels.slice(0, MARKS.length).map((level, at) => ({
          key: level.key,
          name: level.name,
          mark: (
            <span aria-hidden="true" className="flex h-3 w-2 shrink-0 items-end">
              <span className={mark(at)} />
            </span>
          ),
        }))}
      />
      <div aria-hidden="true" className="flex h-8 w-full items-stretch">
        {blocks.map((block) => (
          <div
            key={block.key}
            title={[`${block.name}: ${block.figure}`, levels[block.level]?.name]
              .filter(Boolean)
              .join(", ")}
            data-level={block.level}
            className="flex flex-1 items-end px-px first:pl-0 last:pr-0"
          >
            <div className={mark(block.level)} />
          </div>
        ))}
      </div>
      <Disclosure summary="Show the figures" className="text-sm">
        <ItemTable
          caption={label}
          columns={columns}
          items={blocks}
          keyOf={(block) => block.key}
          empty={{ title: "No figures", body: "Nothing in this tracker yet." }}
        />
      </Disclosure>
    </figure>
  );
}
