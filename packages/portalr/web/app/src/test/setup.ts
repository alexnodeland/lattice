// The kit's styles, as the app loads them, so a component sits and moves as it does there.
import "@portalr/ui/styles.css";
import { beforeEach } from "vitest";

// The files share one origin, and so what a browser keeps: which chats it has read, a chat's
// model, a draft, the panel folded away. Each test starts as a browser that has kept nothing.
beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});
