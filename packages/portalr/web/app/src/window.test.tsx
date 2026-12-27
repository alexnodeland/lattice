import { test } from "vitest";
import { WINDOW } from "../../ui/src/test/window";
import { windowIsKept } from "../../ui/src/test/window-kept";

test("the window keeps its size across two page.viewport calls, while the frame's follows them", () =>
  windowIsKept(WINDOW));
