/** The level a page's settings are at (portalr ADR-0067, ADR-0115). */

import { SelectField } from "@portalr/ui";
import { Beside } from "./beside";

/**
 * Where: the tenant or one of its workspaces, on the title's line, and beneath it on a narrow
 * page. What it shows says what it is, so its name is for a screen reader alone.
 */
export function Where({
  value,
  options,
  onChange,
}: {
  value: string;
  options: readonly { readonly value: string; readonly label: string }[];
  onChange: (level: string) => void;
}) {
  return (
    <Beside>
      <SelectField
        label={<span className="sr-only">Where</span>}
        className="sm:w-56"
        value={value}
        onValueChange={onChange}
        options={options}
      />
    </Beside>
  );
}
