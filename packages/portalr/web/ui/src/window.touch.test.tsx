import { test } from "vitest";
import { PHONE_WINDOW } from "./test/window";
import { windowIsKept } from "./test/window-kept";

test("the phone's window keeps its size across two page.viewport calls, while the frame's follows them", () =>
  windowIsKept(PHONE_WINDOW));
