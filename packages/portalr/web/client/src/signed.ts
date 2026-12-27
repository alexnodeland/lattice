/**
 * Who is signed in, through Supabase Auth's client alone (portalr ADR-0014), and the token every
 * request and stream carries, for app and admin alike.
 */

import { type Session as AuthSession, GoTrueClient } from "@supabase/auth-js";
import type { Config } from "./rest";
import type { Session, StreamSession } from "./session";

/** The project's own URL, or, when `config.json` names a path, the one at that path on this origin. */
export function authUrl(supabase: string, origin: string): string {
  return new URL("auth/v1", new URL(supabase.replace(/\/?$/, "/"), origin)).toString();
}

/** What the app keeps of a session: its token, and who it is for. */
interface Current {
  readonly token: string;
  readonly user: string;
  readonly email: string | null;
}

/** The statuses with which GoTrue says a refresh token is no longer good: bad, missing or not allowed. */
const SESSION_GONE = new Set([400, 401, 403]);

const kept = (session: AuthSession | null): Current | null =>
  session && {
    token: session.access_token,
    user: session.user.id,
    email: session.user.email ?? null,
  };

/** What a session did that a stream must follow: its token was refreshed, or it ended. */
export type SessionChange = "refreshed" | "ended";

/**
 * Let go of the composers' unsent words this tab keeps (portalr ADR-0058): whoever signs in next,
 * here, finds none of them. Refused storage keeps none.
 */
export function forgetDrafts(): void {
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith("portalr:draft:")) {
        sessionStorage.removeItem(key);
      }
    }
  } catch {
    // storage refused: nothing was kept
  }
}

export class Signed {
  readonly auth: GoTrueClient;
  private current: Current | null = null;
  private leaving = false;
  /**
   * Whether the last session ended on its own (it expired, was refused, or was ended in another
   * tab) and not by the person leaving here: the sign-in page says so.
   */
  ended = false;
  private readonly watchers = new Set<(change: SessionChange) => void>();

  /**
   * `onSignedOut` runs when the session ends: here, in another tab, or as it expires. app and
   * admin keep one session on their one origin, so signing in to either signs in to both.
   */
  constructor(config: Config, onSignedOut: () => void) {
    this.auth = new GoTrueClient({
      url: authUrl(config.supabase.url, location.origin),
      headers: { apikey: config.supabase.key },
      storageKey: "portalr",
      persistSession: true,
      autoRefreshToken: true,
    });
    this.auth.onAuthStateChange((event, session) => {
      this.current = kept(session);
      if (event === "TOKEN_REFRESHED") {
        this.tell("refreshed");
      }
      if (event === "SIGNED_OUT") {
        this.ended = !this.leaving;
        this.leaving = false;
        forgetDrafts();
        this.tell("ended");
        onSignedOut();
      }
    });
  }

  /** Who is signed in, by Supabase Auth's id for them, once the stored session is read; or null. */
  async signedIn(): Promise<string | null> {
    const { data } = await this.auth.getSession();
    const { session } = data;
    this.current = kept(session);
    return this.current?.user ?? null;
  }

  /** The signed-in person's email, as Supabase Auth has it, to name them by; or null. */
  email(): string | null {
    return this.current?.email ?? null;
  }

  /**
   * Asks Supabase Auth for a fresh token now, and says whether it gave one: for a stream the
   * server stopped knowing who is asking of. The refresh is also heard as `refreshed`, which
   * connects every stream again. Only an answer that says the session is no longer good, which
   * for a refresh token is GoTrue's 400, 401 or 403, signs the person out; a 429, a 5xx and a
   * network that couldn't be reached don't, and the person may connect again.
   */
  async renew(): Promise<boolean> {
    const { data, error } = await this.auth.refreshSession();
    if (error === null && data.session !== null) {
      return true;
    }
    if (error === null || (error.status !== undefined && SESSION_GONE.has(error.status))) {
      await this.auth.signOut({ scope: "local" });
    }
    return false;
  }

  /** End the session in this browser alone: another tab's or device's stays. */
  signOut(): Promise<unknown> {
    this.leaving = true;
    return this.auth.signOut({ scope: "local" });
  }

  /** Calls `watcher` each time the session is refreshed or ends, until the returned function is. */
  watch(watcher: (change: SessionChange) => void): () => void {
    this.watchers.add(watcher);
    return () => this.watchers.delete(watcher);
  }

  private tell(change: SessionChange): void {
    for (const watcher of this.watchers) {
      watcher(change);
    }
  }

  /** What a workspace's stream in `tenant` carries: the current token, or none once signed out. */
  streamSession(tenant: string): StreamSession {
    return { token: this.current?.token ?? null, tenant };
  }

  /** The session a request carries now: REST reads name their tenant themselves. */
  session(): Session {
    return { token: this.current?.token ?? null };
  }
}
