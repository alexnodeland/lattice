import { createFileRoute, redirect } from "@tanstack/react-router";

/** Where the proposals were, before the Inbox held them (portalr ADR-0105): a link kept goes on. */
export const Route = createFileRoute("/_signed/t/$tenant/w/$workspace/proposals")({
  beforeLoad: ({ params, location }) => {
    throw redirect({
      to: "/t/$tenant/w/$workspace/inbox",
      params,
      hash: location.hash,
      replace: true,
    });
  },
});
