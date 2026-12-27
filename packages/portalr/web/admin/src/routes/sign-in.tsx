import { SignIn, signInRefused } from "@portalr/ui";
import { createFileRoute, redirect, useNavigate } from "@tanstack/react-router";

export const Route = createFileRoute("/sign-in")({
  head: ({ match }) => ({
    meta: [{ title: match.context.title("Sign in") }],
  }),
  beforeLoad: async ({ context }) => {
    if ((await context.signed.signedIn()) !== null) {
      throw redirect({ to: "/" });
    }
  },
  component: SigningIn,
});

/** Sign in with an email and a password, through Supabase Auth. */
function SigningIn() {
  const { signed } = Route.useRouteContext();
  const navigate = useNavigate();
  return (
    <SignIn
      notice={signed.ended ? "Your session ended. Sign in again." : undefined}
      ui="admin"
      onSignIn={async (email, password) => {
        const { error } = await signed.auth.signInWithPassword({ email, password });
        if (error) {
          return signInRefused(error);
        }
        await navigate({ to: "/" });
        return null;
      }}
    />
  );
}
