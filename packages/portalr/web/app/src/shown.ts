/** Which chats a list shows, kept in its address: all of them unless `show` says otherwise. */
export const shownIn = ({ show }: Record<string, unknown>): { show?: "needs" | "working" } =>
  show === "needs" || show === "working" ? { show } : {};
