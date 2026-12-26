/**
 * A page in its workspace's frame (portalr ADR-0113): where the page can't be read, or isn't the
 * reader's to see, what went wrong stands in the page's place, and the panel and a phone's places
 * stay. What fails outside the frame is the root's to show, on a page of its own.
 */

import { Refused } from "@portalr/client";
import {
  Button,
  ButtonLink,
  FailureAlert,
  focusPageHeading,
  NotFound,
  PageHeader,
} from "@portalr/ui";
import { useQueryErrorResetBoundary } from "@tanstack/react-query";
import {
  CatchBoundary,
  type ErrorComponentProps,
  isNotFound,
  Link,
  useMatches,
  useParams,
  useRouter,
} from "@tanstack/react-router";
import type { ReactNode } from "react";

export function InFrame({ children }: { children: ReactNode }) {
  // Another page, or this one read again, is drawn afresh.
  const shown = useMatches({ select: (matches) => matches.at(-1) });
  return (
    <CatchBoundary
      getResetKey={() => shown}
      errorComponent={Unread}
      onCatch={(error) => {
        // A page that isn't there has a page that says so.
        if (isNotFound(error)) {
          throw error;
        }
      }}
    >
      {children}
    </CatchBoundary>
  );
}

function Unread({ error }: ErrorComponentProps) {
  const router = useRouter();
  const queries = useQueryErrorResetBoundary();
  const { tenant, workspace } = useParams({ from: "/_signed/t/$tenant/w/$workspace" });
  if (error instanceof Refused && error.status === 403) {
    return (
      <NotFound
        title="You can't see this page"
        action={
          <ButtonLink
            render={
              <Link
                to="/t/$tenant/w/$workspace"
                params={{ tenant, workspace }}
                activeOptions={{ exact: true }}
              />
            }
          >
            The workspace's Home
          </ButtonLink>
        }
      >
        Someone who manages {workspace} can give you access.
      </NotFound>
    );
  }
  return (
    <>
      <PageHeader title="This page couldn't be read" focus />
      <FailureAlert error={error} />
      <Button
        className="self-start"
        onClick={() => {
          queries.reset();
          // The button goes with the page it stood in for, and the focus with it.
          void router.invalidate().then(() => requestAnimationFrame(focusPageHeading));
        }}
      >
        Try again
      </Button>
    </>
  );
}
