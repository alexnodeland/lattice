/**
 * What the Access area asks grantr, on the tenant: each of its parts reads with the action its
 * changes take, so a part shows only where its read is allowed, and Access only where one is.
 */

import {
  allowedIn,
  changedAccess,
  type createQueries,
  type GrantrApi,
  type Names,
  type Refusal,
  shortId,
  usePeople,
} from "@portalr/client";
import { useSuspenseQuery } from "@tanstack/react-query";
import { getRouteApi, notFound } from "@tanstack/react-router";
import { useCallback, useMemo } from "react";
import type { Context } from "./context";

type Member = GrantrApi.components["schemas"]["Member"];
type Grantee = GrantrApi.components["schemas"]["Grantee"];
type Subject = GrantrApi.components["schemas"]["Subject"];
type Resource = GrantrApi.components["schemas"]["Resource"];

/**
 * Every action a tenant's screens in admin ask grantr about, on the tenant, in one read per
 * screen: Access's, reading the audit log, which puts Audit on the rail, switching integrations,
 * which puts Integrations there, and reading rule runs, which puts Runs there.
 */
export const TENANT_ACTIONS = [
  "grantr:add_member",
  "grantr:remove_member",
  "grantr:manage_groups",
  "grantr:issue_key",
  "grantr:revoke_key",
  "grantr:define_role",
  "grantr:grant",
  "grantr:revoke",
  "grantr:delete_tenant",
  "grantr:read_audit",
  "grantr:manage_integrations",
  "grantr:manage_settings",
  "portalr:read_telemetry",
  "portalr:read_spend",
  "reflexr:read_runs",
] as const;

/** Each part of Access, and the action its read takes. */
export const PARTS = [
  { part: "members", label: "Members", reads: "grantr:add_member" },
  { part: "groups", label: "Groups", reads: "grantr:manage_groups" },
  { part: "keys", label: "Keys", reads: "grantr:issue_key" },
  { part: "roles", label: "Roles", reads: "grantr:define_role" },
  { part: "grants", label: "Grants", reads: "grantr:grant" },
] as const;

/** The one read of grantr's checks a screen of Access makes. */
const accessIn = (queries: ReturnType<typeof createQueries>, tenant: string) =>
  allowedIn(queries, tenant, { kind: "tenant" }, TENANT_ACTIONS);

/** What grantr allows in the tenant, from the checks' cache where they are there. */
export async function allowedNow(
  { queries, queryClient }: Pick<Context, "queries" | "queryClient">,
  tenant: string,
): Promise<ReadonlySet<string>> {
  const checks = accessIn(queries, tenant);
  return checks.select(await queryClient.ensureQueryData(checks));
}

/** A part's gate, before it loads: a part whose read grantr doesn't allow is not found. */
export async function opening(
  context: Pick<Context, "queries" | "queryClient">,
  tenant: string,
  reads: (typeof TENANT_ACTIONS)[number],
): Promise<void> {
  if (!(await allowedNow(context, tenant)).has(reads)) {
    throw notFound();
  }
}

/** Whether any part of Access may be read: whether Access joins the rail. */
export const anyPart = (allowed: ReadonlySet<string>) =>
  PARTS.some(({ reads }) => allowed.has(reads));

/** A member's kind, as people read it. */
export const KIND: Record<Member["kind"], string> = {
  user: "person",
  service_principal: "service principal",
};

/**
 * A member as people read it: a person by their email, or a short id where there is none, a
 * service principal by its id, and the kind beside it, such as "ci (service principal)".
 */
export const who = (member: Member, names: Names = shortId) =>
  `${member.kind === "user" ? names(member.id) : member.id} (${KIND[member.kind]})`;

/** Anyone grantr names: a member, a grantee, or the maker of a change. */
export type Named = Member | Grantee | Subject;

/** The ids of the people among some of them: the ones whose emails a screen asks for. */
export const peopleIn = (named: Iterable<Named>) =>
  [...named].flatMap((one) => (one.kind === "user" ? [one.id] : []));

/**
 * Members in the order Access lists them, as they are named: people first by what is shown of them,
 * their email where known, then service principals, each by id. A person is ordered by their short
 * id until their email arrives, so the order changes once.
 */
export const byKindThenName = (names: Names) => (a: Member, b: Member) => {
  const shown = (member: Member) => (member.kind === "user" ? names(member.id) : member.id);
  return (
    Number(a.kind !== "user") - Number(b.kind !== "user") ||
    shown(a).localeCompare(shown(b)) ||
    a.id.localeCompare(b.id)
  );
};

/** Members in the order Access lists them: people first, then service principals, each by id. */
export const byKind = (a: Member, b: Member) =>
  Number(a.kind !== "user") - Number(b.kind !== "user") || a.id.localeCompare(b.id);

/** Whom a grant is to, as people read it: a member as `who` names them, a group, or a rule. */
export function whom(grantee: Grantee, names: Names = shortId): string {
  switch (grantee.kind) {
    case "group":
      return `${grantee.id} (group)`;
    case "rule":
      return `${grantee.rule} (automation in ${grantee.workspace})`;
    default:
      return who(grantee, names);
  }
}

/**
 * Whom a grant is to, in a sentence: a person by their id alone, and anyone else named for what
 * they are, as in "Make bob admin of acme?" or "Make the group ops admin of acme?". A person and
 * a service principal may share an id, so the second is never taken for the first.
 */
export function whomIn(grantee: Grantee, names: Names = shortId): string {
  switch (grantee.kind) {
    case "group":
      return `the group ${grantee.id}`;
    case "service_principal":
      return `the service principal ${grantee.id}`;
    case "rule":
      return `the automation ${grantee.rule} in ${grantee.workspace}`;
    case "user":
      return names(grantee.id);
  }
}

/** What the screen calls the code's kinds of resource (portalr ADR-0104). */
const SAID: Readonly<Record<string, string>> = {
  thread: "chat",
  artifact: "file",
  rule: "automation",
};

/** A kind of resource as people read it: a chat, a file or an automation, or the kind itself. */
export const kindSaid = (kind: string): string => SAID[kind] ?? kind;

/** Where a grant is, as people read it: "the tenant", "workspace ws_1", "chat t_1 in ws_1". */
export function where(on: Resource): string {
  if (on.kind === "tenant" || on.kind === "deployment") {
    return `the ${on.kind}`;
  }
  return on.kind === "workspace"
    ? `workspace ${on.workspace}`
    : `${kindSaid(on.kind)} ${on.id} in ${on.workspace}`;
}

/** A member or a group as a form names it, `kind:id`, since grantr keeps the kinds apart. */
export const keyOf = (grantee: { readonly kind: string; readonly id: string }) =>
  `${grantee.kind}:${grantee.id}`;

/** A grantee from its `kind:id`, or null where it names none of `kinds`, or no id. */
export function fromKey<K extends "user" | "service_principal" | "group">(
  key: string,
  kinds: readonly K[],
): Keyed<K> | null {
  const at = key.indexOf(":");
  const kind = kinds.find((one) => one === key.slice(0, at));
  const id = key.slice(at + 1);
  return at < 0 || kind === undefined || id === "" ? null : keyed(kind, id);
}

/** A kind and an id, one kind at a time, so a union of kinds narrows as grantr's types do. */
type Keyed<K extends string> = K extends unknown ? { kind: K; id: string } : never;

const keyed = <K extends string>(kind: K, id: string) => ({ kind, id }) as Keyed<K>;

/** A name's possessive, as English writes it: "triager's", but "ops'" and "reviewers'". */
export const possessive = (name: string) => (/s$/i.test(name) ? `${name}'` : `${name}'s`);

/** What a form last said: done, or refused, and why. */
export type Said = { readonly said: string; readonly refused: boolean } | null;

/** A refusal of a form's own, before grantr is asked: no status, and why. */
export const refused = (reason: string): Refusal => ({
  outcome: "refused",
  status: 0,
  reasons: [reason],
});

/** "1 member", "2 members". */
export const counted = (count: number, noun: string) => `${count} ${noun}${count === 1 ? "" : "s"}`;

const tenantRoute = getRouteApi("/_signed/t/$tenant");

/**
 * What a screen of Access needs of grantr: what it allows in the tenant, read live, so a change
 * shows at once, and `changed`, which reads grantr's answers again after a change, done or not.
 */
export function useAccess(tenant: string) {
  const { queries, queryClient } = tenantRoute.useRouteContext();
  const checks = useMemo(() => accessIn(queries, tenant), [queries, tenant]);
  const { data: allowed } = useSuspenseQuery(checks);
  const changed = useCallback(
    <A>(answer: Promise<A>) => changedAccess(queryClient, tenant, answer),
    [queryClient, tenant],
  );
  return { allowed, changed };
}

/** The names of some people in a tenant, as the server lets the reader see them. */
export function useNames(tenant: string, ids: Iterable<string>): Names {
  const { queries, config } = tenantRoute.useRouteContext();
  return usePeople(queries, config.people, tenant, ids);
}
