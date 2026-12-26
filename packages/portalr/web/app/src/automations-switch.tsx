import { PageSwitch, PageSwitchLink } from "@portalr/ui";
import { Link } from "@tanstack/react-router";

/** The two pages of Automations, at the top of each (portalr ADR-0113). */
export function AutomationsSwitch(params: { readonly tenant: string; readonly workspace: string }) {
  return (
    <PageSwitch label="Automations and their runs">
      <PageSwitchLink render={<Link to="/t/$tenant/w/$workspace/rules" params={params} />}>
        Automations
      </PageSwitchLink>
      <PageSwitchLink render={<Link to="/t/$tenant/w/$workspace/runs" params={params} />}>
        Runs
      </PageSwitchLink>
    </PageSwitch>
  );
}
