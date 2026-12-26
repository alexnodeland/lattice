/** Files dropped anywhere on a page (portalr ADR-0110). */

import { expect, test } from "vitest";
import { render } from "vitest-browser-react";
import { DropAnywhere } from "./drop-anywhere";

/** What a drag carries: files, or, with none, a page's own words. */
function carried(...files: File[]) {
  const data = new DataTransfer();
  for (const file of files) {
    data.items.add(file);
  }
  if (files.length === 0) {
    data.setData("text/plain", "words");
  }
  return data;
}

/** A drag's event on an element, and whether something said it was handled. */
const drag = (on: Element, type: string, dataTransfer: DataTransfer) =>
  !on.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer }));

const one = () => carried(new File(["a"], "one.docx"));

test("files dragged over the window say what a drop does, until they leave", async () => {
  const screen = await render(<DropAnywhere label="Drop to upload" onFile={() => undefined} />);
  const said = screen.getByText("Drop to upload");
  expect(said.elements()).toHaveLength(0);
  drag(document.body, "dragenter", one());
  await expect.element(said).toBeVisible();
  // Entering what is inside before leaving what is outside is one drag still.
  drag(screen.container, "dragenter", one());
  drag(document.body, "dragleave", one());
  await expect.element(said).toBeVisible();
  drag(screen.container, "dragleave", one());
  await expect.element(said).not.toBeInTheDocument();
});

test("each file dropped is given, and the browser doesn't open it", async () => {
  const given: string[] = [];
  const screen = await render(
    <DropAnywhere label="Drop to upload" onFile={(file) => given.push(file.name)} />,
  );
  const files = carried(new File(["a"], "one.docx"), new File(["b"], "two.pdf"));
  drag(document.body, "dragenter", files);
  expect(drag(document.body, "dragover", files)).toBe(true);
  expect(drag(document.body, "drop", files)).toBe(true);
  expect(given).toEqual(["one.docx", "two.pdf"]);
  await expect.element(screen.getByText("Drop to upload")).not.toBeInTheDocument();
});

test("words dragged on the page, and files something else took, are left alone", async () => {
  const given: string[] = [];
  const onFile = (file: File) => given.push(file.name);
  const screen = await render(
    <>
      <DropAnywhere label="Drop to upload" onFile={onFile} />
      <fieldset data-testid="zone" onDrop={(event) => event.preventDefault()} />
    </>,
  );
  drag(document.body, "dragenter", carried());
  expect(drag(document.body, "dragover", carried())).toBe(false);
  expect(drag(document.body, "drop", carried())).toBe(false);
  expect(screen.getByText("Drop to upload").elements()).toHaveLength(0);
  const zone = screen.getByTestId("zone").element();
  drag(zone, "dragenter", one());
  await expect.element(screen.getByText("Drop to upload")).toBeVisible();
  drag(zone, "drop", one());
  expect(given).toEqual([]);
  await expect.element(screen.getByText("Drop to upload")).not.toBeInTheDocument();
  // Gone with its page.
  await screen.unmount();
  expect(drag(document.body, "drop", one())).toBe(false);
});
