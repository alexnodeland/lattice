import type { ThreadContext } from "@portalr/client";
import { expect, test } from "vitest";
import { standing } from "./chat-standing";
import { limitsOf, sized } from "./test/size";

const off = limitsOf({ auto: { value: false, source: "chat" } });

test.each([
  // With 32,000 tokens at most and a start at 80%: near it from 70% on, and due from 80%.
  [sized(0), null, false],
  [sized(22_399), null, false],
  [sized(22_400), "soon", false],
  [sized(25_599), "soon", false],
  [sized(25_600), "due", false],
  [sized(31_999), "due", false],
  // Full, compacted by itself or not, is little room.
  [sized(32_000), "due", true],
  // With automatic compaction off nothing makes room: it is said from the start on, and not before.
  [sized(25_599, off), null, false],
  [sized(25_600, off), "filling", true],
] as const)("%#: what is near, and whether there is little room", (read, near, tight) => {
  expect(standing(read)).toMatchObject({ near, tight });
});

test("a chat nothing was sent in uses nothing anyone knows of, and is near nothing", () => {
  const read: ThreadContext = {
    ...sized(0),
    fraction_of_maximum: null,
    fill: { ...sized(0).fill, basis: "not_measured", used_tokens: null, fraction: null },
  };
  // A start so early that zero would be near it.
  read.limits = limitsOf({ at: { value: 10, tokens: 3200 } });
  expect(standing(read)).toEqual({
    ...{ used: null, maximum: 32_000, fraction: null, auto: true, at: 10, start: 3200 },
    ...{ near: null, tight: false },
  });
});

test("a maximum nobody set, of a model whose size isn't known, is no maximum, and near nothing", () => {
  const read = sized(5000, limitsOf({ most: { value: null, source: null, ceiling: null } }));
  expect(standing(read)).toMatchObject({ used: 5000, maximum: null, fraction: null, near: null });
});

test("limits that couldn't be read, or that no server told, leave the model's own size", () => {
  for (const limits of [limitsOf({ unread: true, auto: { value: false } }), undefined]) {
    const read = (used: number): ThreadContext => {
      const { limits: _, ...rest } = sized(used);
      return limits ? { ...rest, limits } : rest;
    };
    expect(standing(read(25_599))).toEqual({
      ...{ used: 25_599, maximum: 32_000, fraction: 25_599 / 32_000 },
      ...{ auto: null, at: null, start: null, near: null, tight: false },
    });
    expect(standing(read(25_600))).toMatchObject({ near: null, tight: true });
  }
});

test("a chat whose requests nobody counted is no 0%, has no bar's fraction and is near nothing", () => {
  // The server says no figure; one that did must not be drawn, as any estimate is of part of it.
  for (const said of [
    { used_tokens: null, fraction: null },
    { used_tokens: 31_000, fraction: 0.97 },
  ]) {
    for (const limits of [
      limitsOf({ at: { value: 10, tokens: 3200 } }),
      limitsOf({ unread: true }),
      undefined,
    ]) {
      const base = sized(0);
      const { limits: _, ...rest } = base;
      const read: ThreadContext = {
        ...rest,
        ...(limits ? { limits } : {}),
        fraction_of_maximum: said.fraction,
        fill: { ...base.fill, basis: "uncounted", estimated_tokens: 31_000, ...said },
      };
      expect(standing(read)).toMatchObject({
        used: null,
        fraction: null,
        near: null,
        tight: false,
      });
    }
  }
});
