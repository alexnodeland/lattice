/**
 * What a chat's name is (artifactr's `ThreadTitle`): one line of up to 80 characters. A chat that
 * is started by writing to the agent is named by the first line of what was written, cut to this
 * length; a chat that is renamed has the name that was typed, folded to one line as the server
 * folds it. It imports nothing, so that the first page and the rename dialog's chunk share it.
 */

/** The most characters of a chat's name, as artifactr's `THREAD_TITLE_MAX` says. */
export const TITLE_MAX = 80;

/** A name as artifactr keeps it: one line, its whitespace folded to single spaces. */
export const oneLine = (name: string) => name.split(/\s+/).filter(Boolean).join(" ");
