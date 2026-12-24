"""Envoy's bootstrap, rendered from the operator's purposes: held to a golden configuration, and
to each thing lattice ADR-0033 requires of it."""

import json
from pathlib import Path
from typing import Any

import pytest

from lattice_core.egress import Purpose
from lattice_core.egress.authorizer import UPSTREAM_HEADER, UPSTREAM_HEADERS
from lattice_core.egress.envoy import AUTHORIZER_CLUSTER, render

GOLDEN = Path(__file__).parent / "golden" / "egress-envoy.json"
REGISTRIES = Purpose(key="sandbox:registries", hosts=frozenset({"pypi.org", "*.pythonhosted.org"}))
GITHUB = Purpose(key="connector:github", hosts=frozenset({"api.github.com"}))
PORTS = {REGISTRIES.key: 10000, GITHUB.key: 10001}


def plain(rendered: Any) -> Any:
    """What a reader of the JSON sees."""
    return json.loads(json.dumps(rendered))


def config(**changes: Any) -> Any:
    arguments: dict[str, Any] = {"credentials": {GITHUB.key}} | changes
    return plain(render([GITHUB, REGISTRIES], PORTS, **arguments))


def listener(name: str) -> dict[str, Any]:
    return next(item for item in config()["static_resources"]["listeners"] if item["name"] == name)


def manager(name: str) -> dict[str, Any]:
    return listener(name)["filter_chains"][0]["filters"][0]["typed_config"]


def cluster(name: str) -> dict[str, Any]:
    clusters = config()["static_resources"]["clusters"]
    return next(item for item in clusters if item["name"] == name)


def walk(value: Any) -> Any:
    yield value
    for child in (
        value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    ):
        yield from walk(child)


def test_the_rendered_configuration_is_the_golden_one() -> None:
    assert config() == json.loads(GOLDEN.read_text())


def test_it_is_plain_data_that_json_carries() -> None:
    assert config() == json.loads(json.dumps(config(), sort_keys=True))


def test_each_purpose_has_a_listener_on_its_port_and_the_order_is_stable() -> None:
    listeners = config()["static_resources"]["listeners"]
    assert [
        (item["name"], item["address"]["socket_address"]["port_value"]) for item in listeners
    ] == [
        ("connector:github", 10001),
        ("sandbox:registries", 10000),
    ]
    assert plain(render([REGISTRIES, GITHUB], PORTS, credentials={GITHUB.key})) == config()


@pytest.mark.parametrize("name", [GITHUB.key, REGISTRIES.key])
def test_the_callers_routing_headers_are_stripped_first_in_the_chain(name: str) -> None:
    first, second, last = manager(name)["http_filters"]
    assert first["name"] == "envoy.filters.http.header_mutation"
    removed = [
        mutation["remove"] for mutation in first["typed_config"]["mutations"]["request_mutations"]
    ]
    assert removed == list(UPSTREAM_HEADERS)
    assert UPSTREAM_HEADER in removed
    assert second["name"] == "envoy.filters.http.ext_authz"
    assert last["name"] == "envoy.filters.http.router"


@pytest.mark.parametrize("name", [GITHUB.key, REGISTRIES.key])
def test_the_authorizer_is_asked_over_grpc_and_down_it_refuses(name: str) -> None:
    ext_authz = manager(name)["http_filters"][1]["typed_config"]
    assert ext_authz["failure_mode_allow"] is False
    assert ext_authz["status_on_error"] == {"code": "Forbidden"}
    assert ext_authz["grpc_service"] == {
        "envoy_grpc": {"cluster_name": AUTHORIZER_CLUSTER},
        "timeout": "0.5s",
    }
    assert "http_service" not in ext_authz


def test_the_timeout_and_the_authorizers_address_are_the_operators() -> None:
    changed = config(timeout="2s", authorizer=("authz.internal", 9100))
    clusters = changed["static_resources"]["clusters"]
    endpoint = clusters[0]["load_assignment"]["endpoints"][0]["lb_endpoints"][0]["endpoint"]
    assert endpoint["address"]["socket_address"] == {
        "address": "authz.internal",
        "port_value": 9100,
    }
    filters = changed["static_resources"]["listeners"][0]["filter_chains"][0]["filters"]
    assert (
        filters[0]["typed_config"]["http_filters"][1]["typed_config"]["grpc_service"]["timeout"]
        == "2s"
    )


def test_the_authorizers_cluster_speaks_http2() -> None:
    options = cluster(AUTHORIZER_CLUSTER)["typed_extension_protocol_options"]
    assert options["envoy.extensions.upstreams.http.v3.HttpProtocolOptions"][
        "explicit_http_config"
    ] == {"http2_protocol_options": {}}


def test_each_listener_tells_the_authorizer_its_purpose() -> None:
    for name in (GITHUB.key, REGISTRIES.key):
        for route in manager(name)["route_config"]["virtual_hosts"][0]["routes"]:
            settings = route["typed_per_filter_config"]["envoy.filters.http.ext_authz"][
                "check_settings"
            ]
            assert settings == {"context_extensions": {"purpose": name}}


def test_the_router_suppresses_envoys_headers() -> None:
    for name in (GITHUB.key, REGISTRIES.key):
        assert manager(name)["http_filters"][-1]["typed_config"]["suppress_envoy_headers"] is True


def test_the_routing_header_is_never_stripped_on_a_route() -> None:
    assert not any(
        isinstance(node, dict) and "request_headers_to_remove" in node for node in walk(config())
    )


@pytest.mark.parametrize("name", ["egress-plain", "egress-tls"])
def test_the_clusters_connect_where_the_authorizer_says_and_strip_it_before_codec(
    name: str,
) -> None:
    egress = cluster(name)
    assert egress["type"] == "ORIGINAL_DST"
    assert egress["lb_policy"] == "CLUSTER_PROVIDED"
    assert egress["original_dst_lb_config"] == {
        "use_http_header": True,
        "http_header_name": UPSTREAM_HEADER,
    }
    options = egress["typed_extension_protocol_options"][
        "envoy.extensions.upstreams.http.v3.HttpProtocolOptions"
    ]
    mutation, codec = options["http_filters"]
    assert mutation["name"] == "envoy.filters.http.header_mutation"
    removed = [
        item["remove"] for item in mutation["typed_config"]["mutations"]["request_mutations"]
    ]
    assert removed == list(UPSTREAM_HEADERS)
    assert codec["name"] == "envoy.filters.http.upstream_codec"


def test_a_purpose_that_carries_credentials_gets_envoy_to_originate_tls_and_no_tunnel() -> None:
    assert (
        manager(GITHUB.key)["route_config"]["virtual_hosts"][0]["routes"][0]["route"]["cluster"]
        == "egress-tls"
    )
    assert len(manager(GITHUB.key)["route_config"]["virtual_hosts"][0]["routes"]) == 1
    tls = cluster("egress-tls")
    options = tls["typed_extension_protocol_options"][
        "envoy.extensions.upstreams.http.v3.HttpProtocolOptions"
    ]
    assert options["upstream_http_protocol_options"] == {
        "auto_sni": True,
        "auto_san_validation": True,
    }
    context = tls["transport_socket"]["typed_config"]["common_tls_context"]["validation_context"]
    assert context == {"trusted_ca": {"filename": "/etc/ssl/certs/ca-certificates.crt"}}


def test_a_purpose_without_credentials_may_tunnel_in_plain() -> None:
    routes = manager(REGISTRIES.key)["route_config"]["virtual_hosts"][0]["routes"]
    assert [route["match"] for route in routes] == [{"connect_matcher": {}}, {"prefix": "/"}]
    assert routes[0]["route"]["upgrade_configs"] == [
        {"upgrade_type": "CONNECT", "connect_config": {}}
    ]
    assert {route["route"]["cluster"] for route in routes} == {"egress-plain"}
    tunnel = cluster("egress-plain")
    assert "transport_socket" not in tunnel
    options = tunnel["typed_extension_protocol_options"][
        "envoy.extensions.upstreams.http.v3.HttpProtocolOptions"
    ]
    assert "upstream_http_protocol_options" not in options


def test_the_trust_store_is_the_deployments() -> None:
    changed = config(trust_store="/etc/lattice/ca.pem")
    tls = next(
        item for item in changed["static_resources"]["clusters"] if item["name"] == "egress-tls"
    )
    context = tls["transport_socket"]["typed_config"]["common_tls_context"]["validation_context"]
    assert context["trusted_ca"]["filename"] == "/etc/lattice/ca.pem"


def test_only_the_clusters_a_purpose_needs_are_rendered() -> None:
    only_plain = plain(render([REGISTRIES], {REGISTRIES.key: 1}))["static_resources"]["clusters"]
    secret = plain(render([GITHUB], {GITHUB.key: 1}, credentials=[GITHUB.key]))["static_resources"][
        "clusters"
    ]
    assert [item["name"] for item in only_plain] == [AUTHORIZER_CLUSTER, "egress-plain"]
    assert [item["name"] for item in secret] == [AUTHORIZER_CLUSTER, "egress-tls"]


def test_the_access_log_is_json_with_the_authorizers_metadata_and_nothing_of_the_request() -> None:
    (log,) = manager(GITHUB.key)["access_log"]
    fields = log["typed_config"]["log_format"]["json_format"]
    for key in ("tenant", "workspace", "purpose", "caller", "checked"):
        assert fields[key] == f"%DYNAMIC_METADATA(envoy.filters.http.ext_authz:{key})%"
    text = json.dumps(fields)
    assert "REQ(:METHOD)" in text
    assert "%REQ(" not in text.replace("%REQ(:METHOD)%", "").replace("%REQ(:AUTHORITY)%", "")
    assert "REQUEST_BODY" not in text


@pytest.mark.parametrize(
    ("arguments", "says"),
    [
        ({"ports": {GITHUB.key: 1}}, "no port for sandbox:registries"),
        ({"ports": {GITHUB.key: 1, REGISTRIES.key: 1}}, "share a port"),
        ({"credentials": {"nothing"}}, "nothing carries credentials but isn't a purpose"),
    ],
)
def test_a_configuration_the_operator_got_wrong_is_refused(
    arguments: dict[str, Any], says: str
) -> None:
    given: dict[str, Any] = {"ports": PORTS, "credentials": ()} | arguments
    with pytest.raises(ValueError, match=says):
        render([GITHUB, REGISTRIES], given.pop("ports"), **given)


def test_a_request_is_cut_off_and_only_a_tunnel_has_no_limit() -> None:
    plain = manager(REGISTRIES.key)["route_config"]["virtual_hosts"][0]["routes"]
    assert [route["route"]["timeout"] for route in plain] == ["0s", "60s"]
    secret = manager(GITHUB.key)["route_config"]["virtual_hosts"][0]["routes"]
    assert [route["route"]["timeout"] for route in secret] == ["60s"]
    custom = config(request_timeout="5s")["static_resources"]["listeners"][0]
    routes = custom["filter_chains"][0]["filters"][0]["typed_config"]["route_config"]
    assert [r["route"]["timeout"] for r in routes["virtual_hosts"][0]["routes"]] == ["5s"]
