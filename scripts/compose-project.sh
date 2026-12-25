# shellcheck shell=bash
# Sourced by the scripts that run a compose project of their own (scripts/api, scripts/image, scripts/pg,
# portalr's and the client's `api`, and the web packages' `bdd`), so each run names it the same
# way, and asks for the platform Docker runs on whatever the shell says (scripts/docker-platform).
#
# A fixed name would be shared by every run at once, in other worktrees, say, and the one that
# stopped would take the others' containers and volumes with it. So a run's project is named with
# a token of its own, and the only thing it ever removes, in its EXIT trap, is that project.
#
#   project=$(unique_project portalr-bdd)   # portalr-bdd-3f9a1c0e

DOCKER_DEFAULT_PLATFORM=$("$(dirname "${BASH_SOURCE[0]}")/docker-platform")
export DOCKER_DEFAULT_PLATFORM

# It fails, and prints nothing, if there is no token to be had, so a script that assigns its result
# stops there and never falls back to a name that other runs share.
unique_project() {
  local token
  token=$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')
  [[ -n $token ]] || { echo "unique_project: no random token" >&2; return 1; }
  printf '%s-%s' "${1:?usage: unique_project NAME}" "$token"
}
