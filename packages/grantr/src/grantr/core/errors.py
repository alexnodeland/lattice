"""Why grantr refuses a command that changes access."""

from lattice_core.refusals import Unavailable


class GrantrError(Exception):
    """A command grantr refused. Checks never raise: they answer ``False``."""


class Forbidden(GrantrError):
    """The actor may not do this: it lacks the action, or holds less than it would give."""


class Invalid(GrantrError):
    """The command can't apply: an unknown tenant, role, group or key, or a duplicate."""


class Stale(GrantrError):
    """The command named a version that isn't the current one: someone changed it since."""


class StoreUnreadable(Unavailable):
    """The store can't be read, so the hooks can neither allow nor refuse.

    Only the libraries' ``authorize`` hook raises it. A check answers ``False`` for the same
    failure, as it always has; a hook that said "refused" would tell a stream that the person was
    removed, when the grants store merely blinked.
    """
