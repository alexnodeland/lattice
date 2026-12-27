/**
 * The composers' unsent words, which this tab keeps (portalr ADR-0058): `client`'s `forgetDrafts`
 * lets go of all of them as the person signs out, by the same start of their keys.
 */

/** The key a draft is kept under, by whose it is: the tenant, the person and the place. */
export const draftKey = (draft: string) => `portalr:draft:${draft}`;

/** A tab's kept draft, or null where storage is refused. */
export function stored(key: string): string | null {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

/** Keep a tab's draft, or let it go once it is empty; refused storage keeps nothing. */
export function store(key: string, text: string): void {
  try {
    if (text) {
      sessionStorage.setItem(key, text);
    } else {
      sessionStorage.removeItem(key);
    }
  } catch {
    // storage refused: the draft lives as long as the page
  }
}

/**
 * Take the words written in one place to another, such as a full chat's to a new one: after any
 * already there, so none are lost, and once. `otherwise` goes where nothing is written.
 */
export function moveDraft(from: string, to: string, otherwise: string): void {
  const there = stored(draftKey(to));
  store(draftKey(to), [there, stored(draftKey(from)) || otherwise].filter(Boolean).join("\n\n"));
  store(draftKey(from), "");
}

/**
 * Let go of the words kept for a chat's box, where they are these: a message that was posted
 * need not come back from storage. `start` is the start of the draft's place, such as the tenant
 * and a slash; the person's id is between it and the chat's.
 */
export function forgetWords(start: string, thread: string, words: string): void {
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (
        key.startsWith(draftKey(start)) &&
        key.endsWith(`/${thread}`) &&
        sessionStorage.getItem(key)?.trim() === words.trim()
      ) {
        sessionStorage.removeItem(key);
      }
    }
  } catch {
    // storage refused: nothing was kept
  }
}
