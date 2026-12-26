import { type ReactNode, useId } from "react";
import { Card } from "./card";
import { EmptyState } from "./empty-state";
import { Heading } from "./heading";
import { Table } from "./table";

/**
 * One of an item table's columns: its own key, its heading, and what it shows of each item; and,
 * so stacked tables line up, its width, such as "40%".
 */
export interface Column<T> {
  readonly key: string;
  readonly label: string;
  readonly cell: (item: T) => ReactNode;
  readonly width?: string;
  /** Whether its cells are figures: they sit at the end, on their digits (portalr ADR-0080). */
  readonly numeric?: boolean;
  /**
   * Whether its cells say what they are without its heading, as a time or a person does: a card
   * then shows them alone, and keeps the heading for those who hear the page.
   */
  readonly plain?: boolean;
  /** What a table says, to those who hear it, in a cell with nothing in it. A card leaves it out. */
  readonly absent?: string;
}

/** Whether a cell has nothing in it. */
const nothing = (cell: ReactNode) => cell === null || cell === undefined || cell === false;

/**
 * Items as a table from 640 pixels, the breakpoint the app's run lists use, and as a list of
 * cards below, rather than a table scrolled sideways on a phone (portalr ADR-0021). Only one is
 * shown, so only one is in the accessibility tree: the table named by `caption`, or by the
 * heading `labelledBy` names, each row named by its first cell, or the list, named the same, each
 * card headed and named by its first cell, with the item's actions at the end of that line, or
 * beneath it where they need the room, and the others beside their labels (portalr ADR-0114). A
 * card's heading is one level under what names the table: the page's, for one
 * named by a caption, or the heading named, taken as a section's, unless `level` says where
 * (portalr ADR-0079). With no items, it says so. Columns given widths are laid out to them.
 */
export function ItemTable<T>({
  columns,
  items,
  keyOf,
  named,
  actions,
  empty,
  level,
  ...naming
}: ({ caption: string } | { labelledBy: string }) & {
  /** The level of each card's heading, where the outline above the table isn't the usual. */
  level?: 2 | 3 | 4;
  columns: readonly [Column<T>, ...Column<T>[]];
  items: readonly T[];
  keyOf: (item: T) => string;
  /** Each item's name, where its first cell alone doesn't say which it is. */
  named?: ((item: T) => string) | undefined;
  /** What can be done with an item, such as removing it, in its last cell or beside its card's heading. */
  actions?: ((item: T) => ReactNode) | undefined;
  /** What shows when there are no items: a title, and what will appear. */
  empty: { readonly title: string; readonly body: ReactNode };
}) {
  const prefix = useId();
  const caption = "caption" in naming ? naming.caption : undefined;
  const labelledBy = "labelledBy" in naming ? naming.labelledBy : undefined;
  const fixed = columns.some((column) => column.width !== undefined);
  const headed = level ?? ("caption" in naming ? 2 : 3);
  if (items.length === 0) {
    return <EmptyState title={empty.title}>{empty.body}</EmptyState>;
  }
  const [first, ...rest] = columns;
  /** A row's or card's name: `named`'s, or its first cell's. */
  const name = (item: T, index: number, where: string) =>
    named ? { "aria-label": named(item) } : { "aria-labelledby": id(index, where) };
  const id = (index: number, where: string) => `${prefix}-${where}-${index}`;
  return (
    <>
      <div className="max-sm:hidden">
        <Table {...naming} className={fixed ? "table-fixed" : undefined}>
          <thead>
            <tr>
              {columns.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  style={{ width: column.width }}
                  {...(column.numeric && { "data-num": "" })}
                >
                  {column.label}
                </th>
              ))}
              {actions && (
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {items.map((item, index) => (
              <tr key={keyOf(item)} {...name(item, index, "row")}>
                <th id={id(index, "row")} scope="row">
                  {first.cell(item)}
                </th>
                {rest.map((column) => {
                  const cell = column.cell(item);
                  return (
                    <td key={column.key} {...(column.numeric && { "data-num": "" })}>
                      {nothing(cell) && column.absent ? (
                        <span className="sr-only">{column.absent}</span>
                      ) : (
                        cell
                      )}
                    </td>
                  );
                })}
                {actions && <td className="text-right">{actions(item)}</td>}
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul
        aria-label={caption}
        aria-labelledby={labelledBy}
        className="flex flex-col gap-2 sm:hidden"
      >
        {items.map((item, index) => (
          <li key={keyOf(item)} {...name(item, index, "card")}>
            <Card className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-3">
                <Heading
                  id={id(index, "card")}
                  level={headed}
                  look="subsection"
                  className="min-w-0 grow basis-1/2"
                >
                  {first.cell(item)}
                </Heading>
                {/* A thumb's button is taller than a line: it takes the card's own space above
                    and below it, so a card with one is as close-set as a card without. */}
                {actions && (
                  <div className="-my-2 ml-auto flex flex-wrap items-center justify-end gap-1 empty:hidden">
                    {actions(item)}
                  </div>
                )}
              </div>
              {rest.length > 0 && (
                <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
                  {rest.map((column) => {
                    const cell = column.cell(item);
                    // A card leaves out what an item has nothing for, rather than a label alone.
                    return nothing(cell) ? null : (
                      <div key={column.key} className="contents">
                        <dt className={column.plain ? "sr-only" : "text-muted"}>{column.label}</dt>
                        <dd className={column.plain ? "col-span-2 text-muted" : undefined}>
                          {cell}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              )}
            </Card>
          </li>
        ))}
      </ul>
    </>
  );
}
