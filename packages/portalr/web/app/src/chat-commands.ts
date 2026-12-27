/**
 * What a chat's message box does itself (portalr ADR-0116), under the names people know from Claude
 * Code: `/compact`, `/context` and `/autocompact`. Each does what a control of the chat's options
 * does, and says what came of it where that control does.
 */

import type { ThreadContext } from "@portalr/client";
import type { ComposerCommand, Sent } from "@portalr/ui";
import { loadSize, type Showing } from "./chat-options";
import type { Compacting } from "./chat-standing";
import type { SetsLimit } from "./on-demand/chat-size";

export function chatCommands({
  compacting,
  compact,
  read,
  onLimit,
  onShow,
  onSearch,
}: {
  /** Whether the chat is being compacted as someone here asked. */
  compacting: Compacting | null;
  /** Compact the chat now, with what to keep in mind, where the reader may, and say how it went. */
  compact: ((note: string) => Promise<Compacting>) | undefined;
  /** The chat's size and limits, read first if they haven't been. */
  read: () => Promise<ThreadContext | undefined>;
  /** Change one of the chat's limits, where the reader may. */
  onLimit: ((command: SetsLimit) => Sent) | undefined;
  onShow: (showing: Showing) => void;
  /** Open the search of what was said in the chat, with these words, where the reader may. */
  onSearch: ((words: string) => void) | undefined;
}): readonly ComposerCommand[] {
  return [
    {
      name: "compact",
      takes: "what to keep in mind",
      line: "Make this chat shorter now",
      run:
        compact &&
        (async (note) =>
          compacting === "doing"
            ? { kept: true, said: "This chat is being compacted already." }
            : // The line over the box says how it went; its note is kept to try again.
              { kept: (await compact(note)) !== "done" }),
    },
    {
      name: "search",
      takes: "words",
      line: "Find what was said in this chat",
      run:
        onSearch &&
        (async (words) => {
          onSearch(words);
          return {};
        }),
    },
    {
      name: "context",
      line: "See how much of the model's room this chat uses",
      run: async () => {
        onShow("size");
        return {};
      },
    },
    {
      name: "autocompact",
      takes: "200k or auto",
      line: "Set the most this chat may use",
      run:
        onLimit &&
        (async (rest) => {
          if (rest === "") {
            onShow("limits");
            return {};
          }
          // Not loaded, as offline: the words stay, to be tried again.
          const size = await loadSize().catch(() => null);
          return size
            ? size.limitTo(rest, (await read())?.limits, onLimit)
            : { kept: true, said: "That wasn't saved: this part of the page couldn't be loaded." };
        }),
    },
  ];
}
