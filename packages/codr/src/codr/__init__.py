"""codr: code sessions.

A code session runs a coding agent in a self-hosted sandbox on a repository's clone, and lattice
turns its work into a branch, a change request and a record (lattice RFC-0015). codr will hold the
four ports that sit under it (a forge, a coding agent, an IDE and a sandbox), the session core, and
the adapters behind extras. It imports neither artifactr nor reflexr, and `codr.sandbox` will
import nothing else of codr.

This is the package alone: it has no functionality yet. The documentation, with the decisions and
the plan that builds the rest, is at <https://lattice.alexnodeland.com/codr/>.
"""

from importlib.metadata import version

__version__ = version("codr-ai")

__all__ = ["__version__"]
