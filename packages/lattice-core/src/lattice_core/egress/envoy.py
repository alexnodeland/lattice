"""Envoy's bootstrap for the egress proxy, rendered from the operator's purposes (lattice ADR-0033).

:func:`render` is a pure function from purposes to plain data, which JSON, and so YAML, carries,
with no Envoy dependency. stackr writes it where Envoy reads it. What it renders:

- **One listener per purpose,** on the port the operator gives it, which tells the authorizer the
  purpose (a ``context_extensions`` entry on the route's ``ext_authz``), so a caller can't
  choose another.
- **The routing header is only the authorizer's.** A ``header_mutation`` filter first in each
  listener's chain removes any :data:`~lattice_core.egress.authorizer.UPSTREAM_HEADERS` the caller
  sent, so an allow response without one leaves the cluster nothing to connect to (503). A
  second, in the cluster's upstream HTTP filters before ``upstream_codec``, removes it before the
  request leaves; never a route's ``request_headers_to_remove``, which empties it before the
  cluster reads it.
- **gRPC ``ext_authz``,** with ``failure_mode_allow: false`` and a timeout, so the authorizer
  down refuses everything, and a CONNECT is checked like the rest.
- **``ORIGINAL_DST`` clusters** reading :data:`~lattice_core.egress.authorizer.UPSTREAM_HEADER`:
  Envoy connects to the address the authorizer checked, and never resolves a name. A purpose
  that carries credentials is called as a plain-HTTP forward-proxy request, so its cluster
  originates TLS with ``auto_sni`` and ``auto_san_validation`` against the trust store, and has
  no CONNECT route; any other purpose's cluster is plain, and may tunnel.
- **A request has a time limit,** ``request_timeout``; only a CONNECT tunnel has none.
- **The router suppresses Envoy's headers,** and the JSON access log writes the authorizer's
  metadata, and never bodies, headers or credentials.
"""

from collections.abc import Collection, Mapping
from typing import Final

from pydantic import JsonValue

from lattice_core.egress import Purpose
from lattice_core.egress.authorizer import (
    METADATA,
    METADATA_NAMESPACE,
    UPSTREAM_HEADER,
    UPSTREAM_HEADERS,
)

__all__ = ["AUTHORIZER_CLUSTER", "render"]

AUTHORIZER_CLUSTER: Final = "egress-authorizer"
"""The name of the cluster that holds the authorizer."""

PLAIN_CLUSTER: Final = "egress-plain"
TLS_CLUSTER: Final = "egress-tls"

type Json = dict[str, JsonValue]

_TYPE: Final = "type.googleapis.com/envoy.extensions"
_ROUTER: Final = f"{_TYPE}.filters.http.router.v3.Router"
_HEADER_MUTATION: Final = f"{_TYPE}.filters.http.header_mutation.v3.HeaderMutation"


def _header_mutation() -> Json:
    """Remove what a caller sent in the routing headers."""
    return {
        "name": "envoy.filters.http.header_mutation",
        "typed_config": {
            "@type": _HEADER_MUTATION,
            "mutations": {"request_mutations": [{"remove": name} for name in UPSTREAM_HEADERS]},
        },
    }


def _access_log() -> Json:
    fields: dict[str, JsonValue] = {
        "listener": "%DOWNSTREAM_LOCAL_PORT%",
        "method": "%REQ(:METHOD)%",
        "authority": "%REQ(:AUTHORITY)%",
        "code": "%RESPONSE_CODE%",
        "flags": "%RESPONSE_FLAGS%",
        "upstream_host": "%UPSTREAM_HOST%",
        "bytes_received": "%BYTES_RECEIVED%",
        "bytes_sent": "%BYTES_SENT%",
        "duration_ms": "%DURATION%",
    }
    fields.update({key: f"%DYNAMIC_METADATA({METADATA_NAMESPACE}:{key})%" for key in METADATA})
    return {
        "name": "envoy.access_loggers.file",
        "typed_config": {
            "@type": f"{_TYPE}.access_loggers.file.v3.FileAccessLog",
            "path": "/dev/stdout",
            "log_format": {"json_format": fields},
        },
    }


def _listener(
    purpose: Purpose, port: int, *, credentials: bool, timeout: str, request_timeout: str
) -> Json:
    action: Json = {
        "cluster": TLS_CLUSTER if credentials else PLAIN_CLUSTER,
        "timeout": request_timeout,
    }
    per_route: Json = {
        "@type": f"{_TYPE}.filters.http.ext_authz.v3.ExtAuthzPerRoute",
        "check_settings": {"context_extensions": {"purpose": purpose.key}},
    }

    def route(match: Json, action: Json) -> Json:
        return {
            "match": match,
            "route": action,
            "typed_per_filter_config": {"envoy.filters.http.ext_authz": per_route},
        }

    routes: list[JsonValue] = [route({"prefix": "/"}, action)]
    if not credentials:
        tunnel: Json = {"upgrade_configs": [{"upgrade_type": "CONNECT", "connect_config": {}}]}
        routes.insert(0, route({"connect_matcher": {}}, action | tunnel | {"timeout": "0s"}))
    manager: Json = {
        "@type": f"{_TYPE}.filters.network.http_connection_manager.v3.HttpConnectionManager",
        "stat_prefix": f"egress_{port}",
        "http_protocol_options": {"allow_absolute_url": True},
        "http2_protocol_options": {"allow_connect": True},
        "access_log": [_access_log()],
        "route_config": {
            "name": purpose.key,
            "virtual_hosts": [{"name": purpose.key, "domains": ["*"], "routes": routes}],
        },
        "http_filters": [
            _header_mutation(),
            {
                "name": "envoy.filters.http.ext_authz",
                "typed_config": {
                    "@type": f"{_TYPE}.filters.http.ext_authz.v3.ExtAuthz",
                    "transport_api_version": "V3",
                    "failure_mode_allow": False,
                    "status_on_error": {"code": "Forbidden"},
                    "grpc_service": {
                        "envoy_grpc": {"cluster_name": AUTHORIZER_CLUSTER},
                        "timeout": timeout,
                    },
                },
            },
            {
                "name": "envoy.filters.http.router",
                "typed_config": {"@type": _ROUTER, "suppress_envoy_headers": True},
            },
        ],
    }
    return {
        "name": purpose.key,
        "address": {"socket_address": {"address": "0.0.0.0", "port_value": port}},
        "filter_chains": [
            {
                "filters": [
                    {
                        "name": "envoy.filters.network.http_connection_manager",
                        "typed_config": manager,
                    }
                ]
            }
        ],
    }


def _egress_cluster(name: str, *, tls: bool, trust_store: str) -> Json:
    options: Json = {
        "@type": f"{_TYPE}.upstreams.http.v3.HttpProtocolOptions",
        "explicit_http_config": {"http_protocol_options": {}},
        "http_filters": [
            _header_mutation(),
            {
                "name": "envoy.filters.http.upstream_codec",
                "typed_config": {"@type": f"{_TYPE}.filters.http.upstream_codec.v3.UpstreamCodec"},
            },
        ],
    }
    cluster: Json = {
        "name": name,
        "type": "ORIGINAL_DST",
        "lb_policy": "CLUSTER_PROVIDED",
        "connect_timeout": "5s",
        "original_dst_lb_config": {"use_http_header": True, "http_header_name": UPSTREAM_HEADER},
    }
    if tls:
        options["upstream_http_protocol_options"] = {"auto_sni": True, "auto_san_validation": True}
        cluster["transport_socket"] = {
            "name": "envoy.transport_sockets.tls",
            "typed_config": {
                "@type": f"{_TYPE}.transport_sockets.tls.v3.UpstreamTlsContext",
                "common_tls_context": {
                    "validation_context": {"trusted_ca": {"filename": trust_store}}
                },
            },
        }
    cluster["typed_extension_protocol_options"] = {
        "envoy.extensions.upstreams.http.v3.HttpProtocolOptions": options
    }
    return cluster


def _authorizer_cluster(host: str, port: int) -> Json:
    return {
        "name": AUTHORIZER_CLUSTER,
        "type": "STRICT_DNS",
        "connect_timeout": "1s",
        "typed_extension_protocol_options": {
            "envoy.extensions.upstreams.http.v3.HttpProtocolOptions": {
                "@type": f"{_TYPE}.upstreams.http.v3.HttpProtocolOptions",
                "explicit_http_config": {"http2_protocol_options": {}},
            }
        },
        "load_assignment": {
            "cluster_name": AUTHORIZER_CLUSTER,
            "endpoints": [
                {
                    "lb_endpoints": [
                        {
                            "endpoint": {
                                "address": {"socket_address": {"address": host, "port_value": port}}
                            }
                        }
                    ]
                }
            ],
        },
    }


def render(
    purposes: Collection[Purpose],
    ports: Mapping[str, int],
    *,
    credentials: Collection[str] = (),
    authorizer: tuple[str, int] = ("authorizer", 9001),
    timeout: str = "0.5s",
    request_timeout: str = "60s",
    trust_store: str = "/etc/ssl/certs/ca-certificates.crt",
) -> Json:
    """Render Envoy's bootstrap for the operator's purposes.

    Args:
        purposes: The purposes, each with a listener of its own.
        ports: The port each purpose's listener is on, by its key.
        credentials: The keys of the purposes that carry credentials, called as plain-HTTP
            forward-proxy requests that Envoy opens TLS for.
        authorizer: The authorizer's host and port, serving gRPC.
        timeout: How long the authorizer has to answer a check, as Envoy writes a duration.
        request_timeout: How long a request may take, answer included, before Envoy cuts it off.
            A CONNECT tunnel has none, as it lives as long as the connection it carries.
        trust_store: The deployment's trust store, which an upstream's certificate is checked
            against.

    Returns:
        The bootstrap as plain data: dump it as JSON or YAML.

    Raises:
        ValueError: If a purpose has no port, two share one, or a credential isn't a purpose.
    """
    keys = {purpose.key for purpose in purposes}
    if missing := sorted(keys - ports.keys()):
        raise ValueError(f"no port for {', '.join(missing)}")
    if len({ports[key] for key in keys}) != len(keys):
        raise ValueError("two purposes share a port")
    if unknown := sorted(set(credentials) - keys):
        raise ValueError(f"{', '.join(unknown)} carries credentials but isn't a purpose")
    ordered = sorted(purposes, key=lambda purpose: purpose.key)
    secret = set(credentials)
    listeners: list[JsonValue] = [
        _listener(
            purpose,
            ports[purpose.key],
            credentials=purpose.key in secret,
            timeout=timeout,
            request_timeout=request_timeout,
        )
        for purpose in ordered
    ]
    clusters: list[JsonValue] = [_authorizer_cluster(*authorizer)]
    if keys - secret:
        clusters.append(_egress_cluster(PLAIN_CLUSTER, tls=False, trust_store=trust_store))
    if secret:
        clusters.append(_egress_cluster(TLS_CLUSTER, tls=True, trust_store=trust_store))
    return {"static_resources": {"listeners": listeners, "clusters": clusters}}
