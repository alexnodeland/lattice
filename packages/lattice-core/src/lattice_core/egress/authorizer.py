"""The egress authorizer's decision, as a plain function: what Envoy's ``ext_authz`` asks.

Envoy asks the authorizer about every request (lattice ADR-0033). :func:`authorize` is its
answer, with no server around it: it resolves the destination, checks every address it got with
:func:`lattice_core.egress.decide`, and answers an :class:`Authorization`: allowed, with the
headers to set and remove on the upstream request and the metadata for Envoy's access log, or
refused, with the reason. A gRPC service that speaks ``envoy.service.auth.v3.Authorization``
turns the one into the other's reply.

- **Only the authorizer addresses the upstream.** On allow it sets :data:`UPSTREAM_HEADER` to the
  one checked address and port, which Envoy's ``ORIGINAL_DST`` cluster connects to and nothing
  else, so DNS rebinding can't swap it. A refusal sets none.
- **Credentials don't reach the caller, and the caller's don't reach the upstream.** The proxy's
  own headers and the places a caller might put a credential are always removed; when the
  purpose carries a credential, the header it names is set in their stead.
- **Bodies, and request headers, are never in the answer's metadata.**
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, field_validator

from lattice_core.egress import Address, Destination, Purpose, decide
from lattice_core.taint import Taint

__all__ = [
    "CALLER_CREDENTIALS",
    "METADATA",
    "METADATA_NAMESPACE",
    "PROXY_HEADERS",
    "UPSTREAM_HEADER",
    "UPSTREAM_HEADERS",
    "Authorization",
    "Call",
    "Credential",
    "Resolver",
    "authorize",
]

UPSTREAM_HEADER: Final = "x-lattice-upstream"
"""The header the authorizer answers with the checked ``address:port``, which Envoy's
``ORIGINAL_DST`` cluster reads."""

UPSTREAM_HEADERS: Final = (UPSTREAM_HEADER, "x-lattice-upstream-ip")
"""The headers a caller may never send: Envoy removes them before it asks the authorizer.
Envoy removes a header by its exact name, so each name is listed rather than a prefix."""

PROXY_HEADERS: Final = ("proxy-authorization", "x-lattice-secret")
"""The headers addressed to the proxy, removed from every request that goes out."""

CALLER_CREDENTIALS: Final = ("authorization", "x-api-key")
"""The headers a caller's own credential may be in, removed when the proxy injects one."""

METADATA_NAMESPACE: Final = "envoy.filters.http.ext_authz"
"""The dynamic-metadata namespace Envoy files ``ext_authz``'s answer under."""

METADATA: Final = ("tenant", "workspace", "purpose", "caller", "checked")
"""The keys of the answer's metadata, which Envoy's JSON access log reads: whose call, for what,
and the address checked."""

type Resolver = Callable[[str, int], Sequence[Address]]
"""Resolves a host and port to every address it answers."""


class Call(BaseModel):
    """A request Envoy asks about: who, for which purpose, and where to."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    purpose: str
    """The purpose key the listener it came in on stands for."""
    host: str
    """The host asked for: the request's authority, or a CONNECT's target."""
    port: int = Field(ge=1, le=65535)
    """The port asked for."""
    tenant: str
    """The caller's tenant."""
    workspace: str = ""
    """The caller's workspace, if any."""
    caller: str = ""
    """The session, run or connector the call is for."""
    private_data: bool = False
    """Whether the caller built the URL's path or query from private data."""


class Credential(BaseModel):
    """The credential to set on the upstream request, read by the application from ``Secrets``."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    header: str
    """The header the purpose names, lowercased: ``authorization``, a forge's own. The routing,
    proxy, ``host`` and pseudo headers are refused."""
    value: str = Field(repr=False)
    """Its value, never logged and never answered to the caller."""

    @field_validator("header")
    @classmethod
    def _header(cls, header: str) -> str:
        name = header.lower()
        if name in UPSTREAM_HEADERS or name in PROXY_HEADERS or name == "host" or name[:1] == ":":
            raise ValueError(f"{header} can't carry a credential")
        return name


class Authorization(BaseModel):
    """The authorizer's answer to Envoy."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    allowed: bool
    """Whether the request may go out."""
    reason: str
    """Why, for the log and the caller."""
    status: int = 200
    """The status Envoy answers the caller with if refused: 403."""
    headers: Mapping[str, str] = Field(default_factory=dict[str, str], repr=False)
    """The headers to set on the upstream request, overwriting the caller's."""
    remove: tuple[str, ...] = ()
    """The headers to remove from the upstream request."""
    metadata: Mapping[str, str] = Field(default_factory=dict[str, str])
    """What Envoy's access log writes, under :data:`METADATA`'s keys."""


def _origin(address: Address, port: int) -> str:
    return f"[{address}]:{port}" if address.version == 6 else f"{address}:{port}"


def authorize(
    call: Call,
    purposes: Mapping[str, Purpose],
    resolve: Resolver,
    allowed: Iterable[str],
    taint: Taint,
    /,
    credentials: Collection[str] = (),
    credential: Credential | None = None,
) -> Authorization:
    """Answer whether a request may go out, and how.

    Args:
        call: The request, as the listener and the caller identify it.
        purposes: The operator's purposes by key.
        resolve: Resolves the host to every address it answers; the authorizer, never Envoy,
            resolves it.
        allowed: The host patterns allowed where the call is made: the purpose's hosts, as the
            tenant's and workspace's settings narrow them.
        taint: The caller's taint.
        credentials: The keys of the purposes that carry credentials, the same ones
            :func:`lattice_core.egress.envoy.render` is given: Envoy opens TLS for those alone.
        credential: The credential to inject, which a purpose in ``credentials`` needs and no
            other may have.

    Returns:
        Allow, with the checked address in :data:`UPSTREAM_HEADER`, or a refusal.
    """
    metadata = {
        "tenant": call.tenant,
        "workspace": call.workspace,
        "purpose": call.purpose,
        "caller": call.caller,
        "checked": "",
    }
    purpose = purposes.get(call.purpose)
    if purpose is None:
        return Authorization(
            allowed=False, reason=f"{call.purpose} isn't a purpose", status=403, metadata=metadata
        )
    if (credential is not None) != (call.purpose in credentials):
        # Envoy opens TLS only for the purposes that carry credentials: one injected for any
        # other would leave unencrypted.
        reason = (
            f"{call.purpose} carries a credential, and there is none"
            if credential is None
            else f"{call.purpose} doesn't carry a credential, and there is one"
        )
        return Authorization(allowed=False, reason=reason, status=403, metadata=metadata)
    destination = Destination(
        host=call.host,
        port=call.port,
        addresses=tuple(resolve(call.host, call.port)),
        private_data=call.private_data,
    )
    verdict = decide(destination, purpose, allowed, taint)
    if verdict.address is None:
        return Authorization(allowed=False, reason=verdict.reason, status=403, metadata=metadata)
    checked = _origin(verdict.address, call.port)
    headers = {UPSTREAM_HEADER: checked}
    own = credential.header if credential is not None else None
    if credential is not None:
        headers[credential.header] = credential.value
    remove = [*PROXY_HEADERS, *(name for name in CALLER_CREDENTIALS if name != own)]
    return Authorization(
        allowed=True,
        reason=verdict.reason,
        headers=headers,
        remove=tuple(remove),
        metadata=metadata | {"checked": checked},
    )
