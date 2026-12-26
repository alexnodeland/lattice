import { test } from "vitest";
import { PHONE_WINDOW } from "../../ui/src/test/window";
import { windowIsKept } from "../../ui/src/test/window-kept";

test("the phone's window keeps its size across two page.viewport calls, while the frame's follows them", () =>
  windowIsKept(PHONE_WINDOW));
