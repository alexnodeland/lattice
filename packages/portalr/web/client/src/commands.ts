/**
 * Commands sent over a library's REST rather than its stream, for an answer to every one.
 *
 * A stream answers a command it can't read with an error frame that names no command, so a
 * command typed by hand, such as a rule's JSON, would never settle there. Its REST route answers
 * each request: carried out, refused with the library's rejection, or refused by FastAPI's
 * validation when the body isn't a command at all (portalr ADR-0020).
 */

import type { components as Files } from "./generated/files.openapi";
import type { components as Grantr } from "./generated/grantr.openapi";
import type { components as Portalr } from "./generated/portalr.openapi";
import type { components } from "./generated/reflexr.openapi";
import { refusalSaid, runOn } from "./reasons";
import { type Api, named } from "./rest";

type Command = components["schemas"]["Command"];
type Result = components["schemas"]["CommandResult"];
type GrantRequest = Grantr["schemas"]["GrantRequest"];
type Restriction = Grantr["schemas"]["Restriction"];
type AuditEntry = Grantr["schemas"]["AuditEntry"];
type Member = Grantr["schemas"]["Member"];
type IssuedKey = Grantr["schemas"]["IssuedKey"];
type Invited = Portalr["schemas"]["Invited"];
type CreatedTenant = Portalr["schemas"]["CreatedTenant"];
type IntegrationState = Grantr["schemas"]["IntegrationState"];
type SettingState = Grantr["schemas"]["SettingState"];

/** A setting's value as it is sent: on or off, a number, names, a number for each name, or null. */
export type SettingValue =
  | boolean
  | number
  | readonly string[]
  | Readonly<Record<string, number>>
  | null;
type Checkout = Files["schemas"]["Checkout"];
type Approval = Grantr["schemas"]["ApprovalView"];
type ApprovalSurface = Grantr["schemas"]["ApprovalAnswer"]["surface"];

/** A command's answer: carried out, with what the server answered, or refused, with each reason. */
export type Answer<R = Result> = { readonly outcome: "done"; readonly result: R } | Refusal;

/** A command that wasn't carried out: the status it was answered with (0 for none), and why. */
export interface Refusal {
  readonly outcome: "refused";
  readonly status: number;
  readonly reasons: readonly string[];
  /** The rejection's type, where the server named one and the caller reads it. */
  readonly type?: string;
}

/** FastAPI's account of a body it couldn't validate. */
/**
 * What a field or a form says of a command that wasn't done, after what it would have done: its
 * reasons run on after a colon (`runOn`).
 */
export const refusal = (undone: string, refused: Refusal) =>
  `${undone}: ${refused.reasons.map(runOn).join("; ")}`;

/**
 * What a done command answered, or an error that says why it wasn't done, for a caller that
 * stays open on a throw, such as a confirming dialog.
 */
export function orThrow<R>(undone: string, answer: Answer<R>): R {
  if (answer.outcome === "refused") {
    throw new Error(refusal(undone, answer));
  }
  return answer.result;
}

/**
 * The commands the UIs send over REST, over the given clients: reflexr's, grantr's changes to
 * who may see and do what, and a native file's check-out and its extension. `unsigned` is called
 * when one is refused because no one is signed in, as a read refused so ends the session.
 */
export function createCommands(api: Api, unsigned: () => void = () => {}) {
  /**
   * A request's answer, from what openapi-fetch resolves with: `done` if the server says so of
   * the body it answered.
   */
  async function answer<D>(
    sent: Promise<{ data?: D; error?: unknown; response: Response }>,
    done: (data: D) => boolean = () => true,
  ): Promise<Answer<D>> {
    const answered = await sent.catch(() => null); // fetch throws when nothing answers
    if (answered === null) {
      return { outcome: "refused", status: 0, reasons: ["The server couldn't be reached."] };
    }
    const { data, error, response } = answered;
    if (data !== undefined && done(data)) {
      return { outcome: "done", result: data };
    }
    if (response.status === 401) {
      unsigned();
    }
    return {
      outcome: "refused",
      status: response.status,
      reasons: [await refusalSaid(response.status, data ?? error, true)],
    };
  }
  /** A grantr request in a tenant, with any more of its path: the header names it, as every read sends. */
  const inTenant = <P extends Record<string, string>>(tenant: string, path: P) => ({
    ...named(tenant),
    params: { path: { tenant, ...path } },
  });
  return {
    reflexr: {
      /** Send one command to a workspace, once: the same `id` makes a retry the same command. */
      send: (
        tenant: string,
        ws: string,
        command: Command,
        id: string = crypto.randomUUID(),
      ): Promise<Answer> =>
        answer(
          api.reflexr.POST("frames", "/workspaces/{workspace_id}/commands", {
            ...named(tenant),
            params: { path: { workspace_id: ws } },
            body: { type: "command", command_id: id, command },
          }),
          (result) => result.ok,
        ),
    },
    grantr: {
      /** Grant a role on a resource, such as a thread, to a member of the tenant. */
      grant: (tenant: string, request: GrantRequest): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.POST(
            // A role on the whole tenant asks the caller's confirmation (grantr ADR-0042).
            request.on.kind === "tenant" || request.on.kind === "deployment"
              ? "grantr.grant_on_tenant"
              : "grantr.grant",
            "/grantr/v1/tenants/{tenant}/grants",
            { ...inTenant(tenant, {}), body: request },
          ),
        ),
      /** Take a grant back. */
      revoke: (tenant: string, request: GrantRequest): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.POST("grantr.revoke", "/grantr/v1/tenants/{tenant}/revocations", {
            ...inTenant(tenant, {}),
            body: request,
          }),
        ),
      /** Restrict a thread or artifact to those granted a role on it, or lift that. */
      restrict: (tenant: string, restriction: Restriction): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.POST("grantr.restrict", "/grantr/v1/tenants/{tenant}/restrictions", {
            ...inTenant(tenant, {}),
            body: restriction,
          }),
        ),
      /** Add a user or a service principal to the tenant: a service principal is made so. */
      addMember: (tenant: string, member: Member): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.POST("grantr.add_member", "/grantr/v1/tenants/{tenant}/members", {
            ...inTenant(tenant, {}),
            body: { member },
          }),
        ),
      /** Remove a member, with their grants, their places in groups, and their keys. */
      removeMember: (tenant: string, member: Member): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.DELETE(
            "grantr.remove_member",
            `/grantr/v1/tenants/{tenant}/members/${member.kind}/{member_id}`,
            { ...inTenant(tenant, { member_id: member.id }) },
          ),
        ),
      /** Create a group, or replace its members. */
      defineGroup: (
        tenant: string,
        group: string,
        members: readonly Member[],
      ): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.PUT("grantr.define_group", "/grantr/v1/tenants/{tenant}/groups/{group}", {
            ...inTenant(tenant, { group }),
            body: { members: [...members] },
          }),
        ),
      /** Delete a group, with its grants. */
      deleteGroup: (tenant: string, group: string): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.DELETE("grantr.delete_group", "/grantr/v1/tenants/{tenant}/groups/{group}", {
            ...inTenant(tenant, { group }),
          }),
        ),
      /** Create a custom role, or replace its actions. */
      defineRole: (
        tenant: string,
        name: string,
        actions: readonly string[],
      ): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.PUT("grantr.define_role", "/grantr/v1/tenants/{tenant}/roles/{name}", {
            ...inTenant(tenant, { name }),
            body: { actions: [...actions] },
          }),
        ),
      /** Delete a custom role, with its grants. */
      deleteRole: (tenant: string, name: string): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.DELETE("grantr.delete_role", "/grantr/v1/tenants/{tenant}/roles/{name}", {
            ...inTenant(tenant, { name }),
          }),
        ),
      /** Issue a key for a service principal: its secret is in the answer, and nowhere after. */
      issueKey: (tenant: string, principal: string): Promise<Answer<IssuedKey>> =>
        answer(
          api.grantr.POST("grantr.issue_key", "/grantr/v1/tenants/{tenant}/keys", {
            ...inTenant(tenant, {}),
            body: { principal },
          }),
        ),
      /**
       * Turn an integration on or off on the tenant, or with a workspace named, in that workspace;
       * or, with null, unset it there, so it inherits again (grantr ADR-0034). The answer is the
       * integration's state after.
       */
      setIntegration: (
        tenant: string,
        key: string,
        on: boolean | null,
        workspace?: string,
      ): Promise<Answer<IntegrationState>> =>
        answer(
          workspace === undefined
            ? api.grantr.PUT(
                "grantr.set_integration",
                "/grantr/v1/tenants/{tenant}/integrations/{key}",
                {
                  ...inTenant(tenant, { key }),
                  body: { on },
                },
              )
            : api.grantr.PUT(
                "grantr.set_integration",
                "/grantr/v1/tenants/{tenant}/workspaces/{workspace}/integrations/{key}",
                {
                  ...inTenant(tenant, { workspace, key }),
                  body: { on },
                },
              ),
        ),
      /**
       * Narrow a setting on the tenant, or in a workspace, or unset it with null, at the
       * version read: `If-Match` names it, so a change someone made since is refused, 409.
       */
      setSetting: (
        tenant: string,
        key: string,
        value: SettingValue,
        version: number,
        workspace?: string,
      ): Promise<Answer<SettingState>> => {
        const body = { value: sentValue(value) };
        const header = { "If-Match": `"${version}"` };
        return answer(
          workspace === undefined
            ? api.grantr.PUT("grantr.set_setting", "/grantr/v1/tenants/{tenant}/settings/{key}", {
                ...named(tenant),
                params: { path: { tenant, key }, header },
                body,
              })
            : api.grantr.PUT(
                "grantr.set_setting",
                "/grantr/v1/tenants/{tenant}/workspaces/{workspace}/settings/{key}",
                {
                  ...named(tenant),
                  params: { path: { tenant, workspace, key }, header },
                  body,
                },
              ),
        );
      },
      /** Revoke a key, by its public id. */
      revokeKey: (tenant: string, key: string): Promise<Answer<AuditEntry>> =>
        answer(
          api.grantr.DELETE("grantr.revoke_key", "/grantr/v1/tenants/{tenant}/keys/{key_id}", {
            ...inTenant(tenant, { key_id: key }),
          }),
        ),
      /**
       * Answer an approval as the caller, on the page it is answered on: `portalr`, its own page,
       * or `portalr:confirm`, admin's confirm page (grantr ADR-0040). The answer binds to the
       * arguments the person was shown, by their digest, so it is refused if the call's were
       * others (409). The answer is the approval after it, settled.
       */
      answerApproval: (
        tenant: string,
        approval: Approval,
        given: { readonly approved: boolean; readonly reason?: string | undefined },
        surface: ApprovalSurface,
      ): Promise<Answer<Approval>> =>
        answer(
          api.grantr.POST(
            "grantr.answer_approval",
            "/grantr/v1/tenants/{tenant}/approvals/{approval}/answer",
            {
              ...inTenant(tenant, { approval: approval.id }),
              body: {
                approved: given.approved,
                arguments_digest: approval.arguments_digest,
                reason: given.reason?.trim() || null,
                surface,
              },
            },
          ),
        ),
    },
    portalr: {
      /** Invite someone by email to the tenant, through Supabase Auth, and add them to it. */
      invite: (tenant: string, email: string): Promise<Answer<Invited>> =>
        answer(
          api.portalr.POST("portalr.invite_member", "/portalr/v1/invites", {
            ...named(tenant),
            body: { email },
          }),
        ),
      /**
       * Create a tenant, its first owner invited or found by email, for operators. The answer is
       * the tenant and the owner's user id: the email is not kept, nor answered with.
       */
      createTenant: (tenant: string, ownerEmail: string): Promise<Answer<CreatedTenant>> =>
        answer(
          api.portalr.POST("portalr.create_tenant", "/portalr/v1/deployment/tenants", {
            body: { tenant, owner_email: ownerEmail },
          }),
        ),
    },
    files: {
      /** Check a native file out to the reader, holding it for them: then download its head. */
      checkOut: (tenant: string, ws: string, artifact: string): Promise<Answer<Checkout>> =>
        answer(
          api.files.POST(null, "/workspaces/{workspace_id}/files/{artifact_id}/checkouts", {
            ...named(tenant),
            params: { path: { workspace_id: ws, artifact_id: artifact } },
          }),
        ),
      /** Extend the reader's check-out by its whole length again, from now. */
      extend: (tenant: string, ws: string, checkout: string): Promise<Answer<Checkout>> =>
        answer(
          api.files.POST(null, "/workspaces/{workspace_id}/checkouts/{checkout_id}/extension", {
            ...named(tenant),
            params: { path: { workspace_id: ws, checkout_id: checkout } },
          }),
        ),
    },
  };
}

/** A setting's value as JSON carries it: names and amounts are copied, never shared. */
function sentValue(
  value: SettingValue,
): boolean | number | string[] | Record<string, number> | null {
  if (value === null || typeof value === "boolean" || typeof value === "number") {
    return value;
  }
  return isNames(value) ? [...value] : { ...value };
}

/** Whether a value is names: `Array.isArray` doesn't tell a readonly array from an object. */
const isNames = (
  value: readonly string[] | Readonly<Record<string, number>>,
): value is readonly string[] => Array.isArray(value);
