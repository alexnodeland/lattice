import { cn } from "./cn";
import type { Glyph } from "./icons";

/**
 * One of the kit's icons (`icons.ts`: Phosphor's, regular weight), always beside the word it
 * stands for: hidden from assistive technology, since the word names it, and never a control's
 * only label. Drawn 16 units across, filled in the text's colour; `className` sizes it.
 */
export function Icon({ icon, className }: { icon: Glyph; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      // What tells the kit's own drawing from one a message smuggled in (markdown.test.tsx).
      data-glyph=""
      viewBox="0 0 256 256"
      width={16}
      height={16}
      fill="currentColor"
      className={cn("shrink-0", className)}
    >
      <path d={icon} />
    </svg>
  );
}
