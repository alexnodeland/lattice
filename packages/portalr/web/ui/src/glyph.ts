/**
 * A glyph: the `d` of one path on Phosphor's 256-unit grid (`icons/`, written by `ui:icons`),
 * never a string from anywhere else.
 */
declare const drawn: unique symbol;
export type Glyph = string & { readonly [drawn]: true };
