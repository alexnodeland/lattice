import { Radio } from "@base-ui/react/radio";
import { RadioGroup } from "@base-ui/react/radio-group";
import { useId } from "react";
import { cn } from "./cn";
import { FieldGroup, type Grouped } from "./field-group";
import { Icon } from "./icon";
import { glyphs } from "./icons";
import { FEEDBACK, RING } from "./states";
import { TYPE } from "./type";

/** One of a choice list's options: its value, its name, and what it means in a line. */
export interface ChoiceOption<V extends string> {
  readonly value: V;
  readonly label: string;
  readonly line?: string | undefined;
}

/**
 * A setting chosen among a few, such as in a sheet (portalr ADR-0087): a radio group, each option
 * a bare row (its name, its line, and a check at its end once chosen), named by its name and
 * described by its line; the arrows move and choose, as a radio group's do, and the group is one tab stop. What
 * is chosen takes effect at once: the sheet holding it is closed by its own Close. With `showLabel`
 * the group's name is written above it, as a field's is, with its `hint` beneath.
 */
export function ChoiceList<V extends string>({
  label,
  value,
  options,
  onChange,
  disabled = false,
  showLabel = false,
  hint,
}: {
  label: string;
  value: V;
  options: readonly ChoiceOption<V>[];
  onChange: (value: V) => void;
  disabled?: boolean;
  /** Write the group's name above it, rather than say it alone. */
  showLabel?: boolean;
  /** What is said under it, such as why it can't be changed; shown with its label. */
  hint?: string | undefined;
}) {
  const id = useId();
  const group = (named: Grouped | { readonly "aria-label": string }) => (
    <RadioGroup
      {...named}
      value={value}
      disabled={disabled}
      onValueChange={(chosen) => onChange(chosen as V)}
      className="flex flex-col"
    >
      {options.map((option, at) => (
        <Radio.Root
          key={option.value}
          value={option.value}
          aria-label={option.label}
          {...(option.line && { "aria-describedby": `${id}-${at}` })}
          className={cn(
            // Its words line up with the group's name; what the pointer rests on is a little wider.
            "-mx-(--question-option-pad-x) flex cursor-pointer items-center justify-between gap-3 rounded-(--question-option-radius) px-(--question-option-pad-x) py-(--question-option-pad-y) text-start text-sm hover:not-data-disabled:bg-wash data-disabled:cursor-not-allowed data-disabled:text-muted",
            RING,
            FEEDBACK,
          )}
        >
          <span className="flex min-w-0 flex-col">
            <span className="font-medium">{option.label}</span>
            {option.line && (
              <span id={`${id}-${at}`} className="text-muted text-xs">
                {option.line}
              </span>
            )}
          </span>
          <Radio.Indicator className="shrink-0 text-accent">
            <Icon icon={glyphs.check} />
          </Radio.Indicator>
        </Radio.Root>
      ))}
    </RadioGroup>
  );
  return showLabel ? (
    <FieldGroup label={<span className={TYPE.labelQuiet}>{label}</span>} hint={hint}>
      {group}
    </FieldGroup>
  ) : (
    group({ "aria-label": label })
  );
}
