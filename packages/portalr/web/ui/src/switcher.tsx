import { Menu } from "@base-ui/react/menu";
import type { ReactElement } from "react";
import { cn } from "./cn";
import { Icon } from "./icon";
import { glyphs } from "./icons";
import { groupLabel, item, popup, separator } from "./menu";
import { FEEDBACK, RING } from "./states";

/** The switchers' trigger: where the person is, bare until hovered, as the header's other triggers are. */
const trigger = cn(
  "inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-(--header-trigger-radius) px-(--header-trigger-pad-x) py-(--header-trigger-pad-y) font-semibold text-fg text-sm hover:bg-wash",
  RING,
  FEEDBACK,
);

/** A tenant or a workspace to choose, by its id, with a word about it. */
export type Choice = { readonly id: string; readonly detail?: string };

function Choices({
  label,
  choices,
  chosen,
  onChoose,
}: {
  label: string;
  choices: readonly Choice[];
  /** The id chosen now, if one is. */
  chosen?: string | undefined;
  onChoose: (id: string) => void;
}) {
  return (
    <Menu.Group>
      <Menu.GroupLabel className={groupLabel}>{label}</Menu.GroupLabel>
      <Menu.RadioGroup value={chosen ?? ""} onValueChange={(id: string) => onChoose(id)}>
        {choices.map(({ id, detail }) => (
          <Menu.RadioItem key={id} value={id} className={item}>
            <span className="data-checked:font-semibold">{id}</span>
            <span className="flex items-center gap-2 text-muted text-xs">
              {detail}
              <Menu.RadioItemIndicator className="text-accent">
                <Icon icon={glyphs.check} />
              </Menu.RadioItemIndicator>
            </span>
          </Menu.RadioItem>
        ))}
      </Menu.RadioGroup>
    </Menu.Group>
  );
}

/**
 * Where a person is: their tenant and workspace, or the tenant alone where they are choosing a
 * workspace, and a menu of the others to move to. Choosing hands the id to the caller, which
 * navigates.
 */
export function Switcher({
  tenant,
  workspace,
  tenants,
  workspaces,
  onTenant,
  onWorkspace,
  every,
}: {
  tenant: string;
  /** The workspace they are in; none on the tenant's list of workspaces. */
  workspace?: string;
  tenants: readonly Choice[];
  /** The workspaces in this tenant. */
  workspaces: readonly Choice[];
  onTenant: (id: string) => void;
  onWorkspace: (id: string) => void;
  /** A link to every workspace in the tenant, such as the router's, shown under them. */
  every?: ReactElement;
}) {
  return (
    <Menu.Root>
      <Menu.Trigger
        aria-label={
          workspace === undefined ? `Tenant: ${tenant}` : `Workspace: ${tenant}, ${workspace}`
        }
        className={trigger}
      >
        {/* The workspace alone, its first letter on a chip, or the tenant where none is chosen; the
            tenant is in the name and in the menu (portalr ADR-0105). The letter is drawn, not said. */}
        <span
          aria-hidden="true"
          data-initial={(workspace ?? tenant).charAt(0).toUpperCase()}
          className="grid size-6 shrink-0 place-items-center rounded-md bg-wash text-accent text-xs before:content-[attr(data-initial)]"
        />
        <span aria-hidden="true" className="truncate">
          {workspace ?? tenant}
        </span>
        <Icon icon={glyphs.chevronDown} className="text-muted" />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner sideOffset={12} align="start" className="z-50">
          <Menu.Popup className={popup}>
            <Choices
              label={`Workspaces in ${tenant}`}
              choices={workspaces}
              chosen={workspace}
              onChoose={onWorkspace}
            />
            {every && <Menu.Separator className={separator} />}
            {every && (
              <Menu.LinkItem render={every} className={item}>
                Every workspace in {tenant}
              </Menu.LinkItem>
            )}
            <Menu.Separator className={separator} />
            <Choices label="Tenants" choices={tenants} chosen={tenant} onChoose={onTenant} />
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

/**
 * Where an admin is: a tenant, or every tenant, and a menu of the others. Choosing a tenant hands
 * its id to the caller; `everyTenant`, the link for operators, is offered only where given.
 */
export function TenantSwitcher({
  tenant,
  tenants,
  onTenant,
  everyTenant,
}: {
  /** The tenant chosen, or null for every tenant. */
  tenant: string | null;
  tenants: readonly Choice[];
  onTenant: (id: string) => void;
  /** A link to every tenant, such as the router's, for whoever may see them all. */
  everyTenant?: ReactElement;
}) {
  const named = tenant ?? "All tenants";
  return (
    <Menu.Root>
      <Menu.Trigger aria-label={`Tenant: ${named}`} className={trigger}>
        <span aria-hidden="true" className="truncate">
          {named}
        </span>
        <Icon icon={glyphs.chevronDown} className="ml-auto text-muted" />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner sideOffset={12} align="start" className="z-30">
          <Menu.Popup className={popup}>
            {tenants.length > 0 && (
              <Choices
                label="Tenants"
                choices={tenants}
                chosen={tenant ?? ""}
                onChoose={onTenant}
              />
            )}
            {everyTenant && tenants.length > 0 && <Menu.Separator className={separator} />}
            {everyTenant && (
              <Menu.LinkItem render={everyTenant} className={item}>
                All tenants
              </Menu.LinkItem>
            )}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}
