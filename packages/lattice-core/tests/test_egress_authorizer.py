"""The egress authorizer's decision: resolve, check every address, answer the one checked
(lattice ADR-0033)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from ipaddress import ip_address

import pytest
from pydantic import ValidationError

from lattice_core.egress import Address, Purpose
from lattice_core.egress.authorizer import (
    METADATA,
    UPSTREAM_HEADER,
    Authorization,
    Call,
    Credential,
    Resolver,
    authorize,
)
from lattice_core.taint import Cause, Clean, Tainted

PUBLIC = "140.82.112.6"
GITHUB = Purpose(key="connector:github", hosts=frozenset({"api.github.com"}))
PURPOSES = {GITHUB.key: GITHUB}


def answers(*addresses: str) -> Resolver:
    def resolve(host: str, port: int) -> Sequence[Address]:
        return tuple(ip_address(address) for address in addresses)

    return resolve


def ask(
    *addresses: str,
    host: str = "api.github.com",
    credential: Credential | None = None,
    credentials: tuple[str, ...] | None = None,
    allowed: tuple[str, ...] = ("api.github.com",),
    **changes: object,
) -> Authorization:
    call = Call.model_validate(
        {"purpose": GITHUB.key, "host": host, "port": 443, "tenant": "t1"} | changes
    )
    if credentials is None:
        credentials = () if credential is None else (GITHUB.key,)
    return authorize(
        call,
        PURPOSES,
        answers(*addresses),
        allowed,
        Clean(),
        credentials=credentials,
        credential=credential,
    )


def test_a_credential_goes_only_where_envoy_opens_tls() -> None:
    answer = ask(PUBLIC, credential=Credential(header="authorization", value="s3"), credentials=())
    assert (answer.allowed, answer.status, answer.headers) == (False, 403, {})
    assert "doesn't carry a credential" in answer.reason


def test_a_purpose_that_carries_a_credential_is_refused_without_one() -> None:
    answer = ask(PUBLIC, credentials=(GITHUB.key,))
    assert (answer.allowed, answer.status, answer.headers) == (False, 403, {})
    assert "there is none" in answer.reason


def test_an_allowed_call_is_answered_the_one_checked_address_and_port() -> None:
    answer = ask(PUBLIC, workspace="w1", caller="run-9")
    assert answer.allowed
    assert answer.status == 200
    assert answer.headers == {UPSTREAM_HEADER: f"{PUBLIC}:443"}
    assert answer.metadata == {
        "tenant": "t1",
        "workspace": "w1",
        "purpose": GITHUB.key,
        "caller": "run-9",
        "checked": f"{PUBLIC}:443",
    }
    assert set(answer.metadata) == set(METADATA)


def test_an_ipv6_address_is_bracketed() -> None:
    assert ask("2606:50c0:8000::154").headers == {UPSTREAM_HEADER: "[2606:50c0:8000::154]:443"}


def test_the_callers_own_credentials_never_reach_the_upstream() -> None:
    assert ask(PUBLIC).remove == (
        "proxy-authorization",
        "x-lattice-secret",
        "authorization",
        "x-api-key",
    )


def test_a_credentials_header_is_lowercased_so_it_is_set_and_not_removed() -> None:
    answer = ask(PUBLIC, credential=Credential(header="Authorization", value="v"))
    assert answer.headers == {UPSTREAM_HEADER: f"{PUBLIC}:443", "authorization": "v"}
    assert "authorization" not in answer.remove


@pytest.mark.parametrize(
    "header",
    ["x-lattice-upstream", "X-Lattice-Upstream-IP", "proxy-authorization", "Host", ":path"],
)
def test_a_credential_cant_be_in_the_routing_proxy_or_pseudo_headers(header: str) -> None:
    with pytest.raises(ValidationError):
        Credential(header=header, value="v")


def test_a_credential_is_set_over_the_callers_and_the_other_places_for_one_are_removed() -> None:
    answer = ask(PUBLIC, credential=Credential(header="authorization", value="Bearer s3cret"))
    assert answer.headers == {UPSTREAM_HEADER: f"{PUBLIC}:443", "authorization": "Bearer s3cret"}
    assert answer.remove == ("proxy-authorization", "x-lattice-secret", "x-api-key")


def test_a_forges_own_header_replaces_the_callers_authorization() -> None:
    answer = ask(PUBLIC, credential=Credential(header="x-forge-token", value="t"))
    assert answer.remove == (
        "proxy-authorization",
        "x-lattice-secret",
        "authorization",
        "x-api-key",
    )


def test_a_credential_never_shows_in_the_answers_repr_or_metadata() -> None:
    answer = ask(PUBLIC, credential=Credential(header="authorization", value="Bearer s3cret"))
    assert "s3cret" not in repr(answer)
    assert "s3cret" not in str(answer.metadata)


def test_a_rebound_answer_is_refused_on_any_of_its_addresses() -> None:
    answer = ask(PUBLIC, "127.0.0.1")
    assert not answer.allowed
    assert answer.status == 403
    assert "private or reserved" in answer.reason
    assert UPSTREAM_HEADER not in answer.headers
    assert answer.metadata["checked"] == ""
    assert answer.metadata["tenant"] == "t1"


def test_a_name_that_resolves_to_nothing_is_refused() -> None:
    assert "no address" in ask().reason


def test_a_host_outside_the_universe_is_refused() -> None:
    assert not ask(PUBLIC, host="evil.example").allowed


def test_a_host_the_tenant_narrowed_away_is_refused() -> None:
    assert not ask(PUBLIC, allowed=()).allowed


def test_a_purpose_that_isnt_declared_is_refused() -> None:
    answer = ask(PUBLIC, purpose="connector:other")
    assert not answer.allowed
    assert answer.status == 403
    assert "isn't a purpose" in answer.reason
    assert answer.metadata["purpose"] == "connector:other"


def test_a_tainted_caller_is_narrowed_to_hosts_it_has_seen() -> None:
    cause = Cause(capability="reader.read_page", at=datetime(2026, 10, 31, tzinfo=UTC))
    call = Call(purpose=GITHUB.key, host="api.github.com", port=443, tenant="t1")
    taint = Tainted(causes=(cause,), seen_hosts=frozenset({"other.example"}))
    answer = authorize(call, PURPOSES, answers(PUBLIC), ("api.github.com",), taint)
    assert not answer.allowed
    assert "wasn't seen" in answer.reason
