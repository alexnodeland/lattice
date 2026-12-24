"""Which models are served on the operator's own hardware, told by name.

A local model is slower to its first token, and its chat template may be stricter than a hosted
provider's, so what waits for a model (artifactr ADR-0095) and what builds one
(:func:`~lattice_core.litellm.litellm_model`) ask the same question here.
"""

from collections.abc import Collection
from typing import Final

__all__ = ["LOCAL_ALIASES", "LOCAL_PREFIXES", "is_local_model"]

LOCAL_PREFIXES: Final = ("lm_studio/", "lmstudio/", "ollama/", "omlx/", "llamacpp/", "vllm/")
"""Name prefixes of models served on the operator's own hardware, as LiteLLM names them."""

LOCAL_ALIASES: Final = ("local", "local-", "local/", "local:")
"""Gateway aliases that name a local model: ``local`` itself, or one that starts with it."""


def is_local_model(name: str, *, local: Collection[str] = (), hosted: Collection[str] = ()) -> bool:
    """Whether a model, by name, is served locally: slower to its first token than a host's.

    ``local`` and ``hosted`` are the application's own say, by exact name, which wins over the
    name's shape; ``hosted`` wins over ``local`` where both name it. Otherwise a name with a
    local provider's prefix (``ollama/``, ``lm_studio/``, ``omlx/``, ``llamacpp/``, ``vllm/``)
    or a ``local`` alias (``local``, ``local-*``, ``local/*``) is local, and any other name, an
    unknown one among them, is hosted.
    """
    if name in hosted:
        return False
    if name in local:
        return True
    lowered = name.lower()
    return lowered == LOCAL_ALIASES[0] or lowered.startswith(LOCAL_PREFIXES + LOCAL_ALIASES[1:])
