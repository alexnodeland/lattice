/**
 * A turn that reached its limit of requests to the model, in its chat: what happened in a
 * sentence, that its work is kept, and, for the chat's latest turn, a way to go on (artifactr
 * ADR-0118).
 */

import { Alert } from "./alert";
import { CommandButton } from "./chat";
import type { Sent } from "./sending";

/**
 * A turn that stopped at its limit, which is no failure: it says so, with the limit it had, and
 * "Go on" where `onGoOn` is, which the chat gives its latest turn to whoever may post.
 */
export function RunLimited({
  limit,
  onGoOn,
}: {
  /** The limit the turn had, from its end; null where the log doesn't say. */
  limit: number | null;
  onGoOn?: () => Sent;
}) {
  const reached = limit === null ? "its limit of requests" : `its limit of ${limit} requests`;
  return (
    <li className="self-stretch">
      <Alert tone="info" live={onGoOn !== undefined}>
        <div className="flex flex-col gap-2">
          <p>This turn reached {reached} to the model. What it did is kept.</p>
          {onGoOn && (
            <span>
              <CommandButton onSend={onGoOn}>Go on</CommandButton>
            </span>
          )}
        </div>
      </Alert>
    </li>
  );
}
