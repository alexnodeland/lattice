/** A row's menu button under a finger (portalr ADR-0108): there always, as there is no hover. */

import { expect, test } from "vitest";
import { render } from "vitest-browser-react";
import { RowMenu } from "./menu";
import { Row, RowLink, Rows } from "./rows";

test("with a finger the row's menu button is shown with no hover, and a finger's size", async () => {
  const screen = await render(
    <Rows label="Chats">
      <Row
        name={<RowLink href="#kitchen">Kitchen plan</RowLink>}
        corner={<RowMenu label="Options for Kitchen plan" items={[]} />}
      />
    </Rows>,
  );
  const button = screen.getByRole("button", { name: "Options for Kitchen plan" }).element();
  expect(getComputedStyle(button).opacity).toBe("1");
  const { width, height } = button.getBoundingClientRect();
  expect(Math.min(width, height)).toBeGreaterThanOrEqual(44);
});
