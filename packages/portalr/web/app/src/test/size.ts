/** What the server says of a chat's size and its limits, for the tests of what shows them. */

import type { ThreadContext } from "@portalr/client";

export type Limits = NonNullable<ThreadContext["limits"]>;

/** A chat's limits: 32,000 tokens at most, compacted by itself at 80%, as nobody changed them. */
export const limitsOf = ({
  most,
  auto,
  at,
  ...rest
}: {
  most?: Partial<Limits["context_max"]>;
  auto?: Partial<Limits["compact_auto"]>;
  at?: Partial<Limits["compact_at"]>;
  model?: string | null;
  unread?: boolean;
} = {}): Limits => ({
  model: "default",
  unread: false,
  context_max: { value: 32_000, source: "model", workspace: null, ceiling: 32_000, ...most },
  compact_auto: { value: true, source: "workspace", workspace: true, ...auto },
  compact_at: { value: 80, source: "workspace", workspace: 80, tokens: 25_600, ...at },
  compact_how: { value: "newest", source: "workspace", workspace: "newest" },
  compact_keep: { value: 40, source: "workspace", workspace: 40 },
  ...rest,
});

/** A measured chat that uses `used` tokens of its maximum. */
export const sized = (used: number, limits: Limits = limitsOf()): ThreadContext => ({
  fill: {
    basis: "measured",
    estimated_tokens: 0,
    fraction: used / 32_000,
    used_tokens: used,
    window: { tokens: 32_000, source: "operator" },
  },
  changed_tokens: 0,
  fraction_of_maximum: limits.context_max.value === null ? null : used / limits.context_max.value,
  limits,
});
