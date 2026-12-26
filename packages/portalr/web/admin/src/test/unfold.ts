/** Opens a setting's line, whose name begins with the setting's, as a reader does (portalr ADR-0115). */

import type { open } from "./admin";

type Screen = Awaited<ReturnType<typeof open>>["screen"];

export const unfold = (screen: Screen, name: string) =>
  screen
    .getByRole("button", { name: new RegExp(`^${name.replace(/[.()']/gu, ".")}`, "u") })
    .click();
