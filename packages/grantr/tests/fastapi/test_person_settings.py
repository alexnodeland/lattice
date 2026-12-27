"""A person's own settings over the admin API (grantr ADR-0044): the path names no person, an
admin reads none of them, and a caller who isn't a person who may is refused first."""

from collections.abc import AsyncIterator

import httpx
import pytest

from grantr.core import ServicePrincipal, User
from grantr.fastapi.openapi import openapi_document
from grantr.grants import Grants, InMemoryStorage
from lattice_core.settings import KNOWN_SETTINGS, context_max, registry
from tests.catalogs import ARTIFACTR
from tests.fastapi.conftest import ALICE, ROOT, app_for

AS_ALICE = {"X-User": "alice"}
AS_BOB = {"X-User": "bob"}
AS_CAROL = {"X-User": "carol"}
AS_STRANGER = {"X-User": "mallory"}
BOB = User(id="bob")
CAROL = User(id="carol")
FAST = "anthropic/fast"
ME = "/tenants/acme/me/settings"


@pytest.fixture
async def grants() -> Grants:
    known = registry(*KNOWN_SETTINGS.values(), context_max([FAST], high=200_000))
    grants = Grants(InMemoryStorage(), catalogs=[ARTIFACTR], settings=known)
    await grants.first_operator(ROOT.id)
    await grants.create_tenant("acme", owner=ALICE.id, by=ROOT)
    for member in (BOB, CAROL):
        await grants.add_member("acme", member, by=ALICE)
    return grants


@pytest.fixture
async def client(grants: Grants) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app_for(grants))
    async with httpx.AsyncClient(transport=transport, base_url="http://grantr/grantr/v1") as client:
        yield client


async def _state(client: httpx.AsyncClient, key: str, headers: dict[str, str]) -> dict[str, object]:
    listed = await client.get(ME, headers=headers)
    [state] = [s for s in listed.json()["settings"] if s["key"] == key]
    assert isinstance(state, dict)
    return state


async def test_a_member_reads_and_sets_their_own_by_version(client: httpx.AsyncClient) -> None:
    listed = await client.get(ME, headers=AS_BOB)
    assert [s["key"] for s in listed.json()["settings"]] == [
        "chat:name",
        "compact:auto",
        "compact:at",
        "compact:how",
        "compact:keep",
        "turn-requests",
        "context-max",
    ]
    set_ = await client.put(
        f"{ME}/compact:at", json={"value": 50}, headers=AS_BOB | {"If-Match": '"0"'}
    )
    assert (set_.status_code, set_.headers["ETag"]) == (200, '"1"')
    assert (set_.json()["person"]["value"], set_.json()["effective"]) == (50, 50)
    stale = await client.put(
        f"{ME}/compact:at", json={"value": 40}, headers=AS_BOB | {"If-Match": '"0"'}
    )
    assert (stale.status_code, stale.json()["detail"]["type"]) == (409, "version_conflict")
    switched = await client.put(f"{ME}/compact:auto", json={"value": False}, headers=AS_BOB)
    assert (switched.json()["person"]["value"], switched.json()["kind"]["type"]) == (
        False,
        "switch",
    )
    amounts = await client.put(f"{ME}/context-max", json={"value": {FAST: 9}}, headers=AS_BOB)
    assert (amounts.json()["effective"], amounts.json()["kind"]["type"]) == ({FAST: 9}, "amounts")
    unset = await client.put(f"{ME}/compact:at", json={"value": None}, headers=AS_BOB)
    assert (unset.json()["person"], unset.json()["version"]) == (None, 2)


async def test_a_value_wider_than_the_tenant_allows_is_refused_saying_which_layer(
    client: httpx.AsyncClient, grants: Grants
) -> None:
    await grants.set_setting("acme", "compact:at", 70, by=ALICE)
    raised = await client.put(f"{ME}/compact:at", json={"value": 75}, headers=AS_BOB)
    assert raised.status_code == 422
    assert raised.json()["detail"] == {
        "type": "invalid",
        "message": "compact:at may be at most 70 here: the tenant's value",
    }
    for key, body in (
        ("compact:at", {"value": True}),
        ("compact:at", {"value": "5"}),
        ("compact:auto", {"value": 1}),
        ("compact:auto", {"value": "on"}),
        ("context-max", {"value": {FAST: True}}),
        ("context-max", {"value": {FAST: 1.5}}),
        ("context-max", {"value": [FAST]}),
        ("compact:at", {}),
    ):
        bad = await client.put(f"{ME}/{key}", json=body, headers=AS_BOB)
        assert bad.status_code == 422, (key, body)
    unknown = await client.put(f"{ME}/<script>", json={"value": 1}, headers=AS_BOB)
    assert unknown.json()["detail"] == {"type": "invalid", "message": "there is no such setting"}
    workspace_only = await client.put(
        f"{ME}/connect-per-hour:freecad", json={"value": 1}, headers=AS_BOB
    )
    assert workspace_only.status_code == 403


async def test_a_person_names_no_one_else_so_what_they_send_is_their_own(
    client: httpx.AsyncClient,
) -> None:
    for extra in ({"user": "bob"}, {"person": "bob"}, {"by": {"kind": "user", "id": "bob"}}):
        await client.put(f"{ME}/compact:at", json={"value": 33, **extra}, headers=AS_CAROL)
    await client.put(
        f"{ME}/compact:at",
        params={"user": "bob", "person": "bob"},
        json={"value": 33},
        headers=AS_CAROL,
    )
    assert (await _state(client, "compact:at", AS_CAROL))["person"] is not None
    assert (await _state(client, "compact:at", AS_BOB))["person"] is None, "bob's is untouched"
    assert (await _state(client, "compact:at", AS_BOB))["effective"] == 80
    by_user = await client.get(ME, params={"user": "carol"}, headers=AS_BOB)
    [state] = [s for s in by_user.json()["settings"] if s["key"] == "compact:at"]
    assert state["person"] is None, "a query names no one else, either"


async def test_an_admin_reads_no_persons_setting_over_the_admin_api(
    client: httpx.AsyncClient,
) -> None:
    await client.put(f"{ME}/compact:at", json={"value": 33}, headers=AS_CAROL)
    for path in ("/tenants/acme/settings", "/tenants/acme/workspaces/w1/settings"):
        listed = await client.get(path, headers=AS_ALICE)
        [state] = [s for s in listed.json()["settings"] if s["key"] == "compact:at"]
        assert (state["tenant"], state["workspace"], state["effective"]) == (None, None, 80)
        assert '"person":' not in listed.text
    audit = await client.get("/tenants/acme/audit", headers=AS_ALICE)
    [entry] = [e for e in audit.json() if e["event"]["type"] == "person_setting_set"]
    assert entry["event"] == {"type": "person_setting_set", "key": "compact:at", "version": 1}
    assert entry["by"] == {"kind": "user", "id": "carol"}
    assert "33" not in str(entry["event"]), "the value is the person's own"
    forbidden = await client.put(
        "/tenants/acme/settings/compact:at", json={"value": 10}, headers=AS_CAROL
    )
    assert forbidden.status_code == 403, "a member narrows no tenant layer"


async def test_a_caller_who_is_no_person_or_no_member_is_refused_before_the_body(
    client: httpx.AsyncClient, grants: Grants
) -> None:
    principal = ServicePrincipal(id="svc")
    await grants.add_member("acme", principal, by=ALICE)
    secret, _ = await grants.issue_key("acme", principal, by=ALICE)
    as_key = {"X-Api-Key": secret}
    await grants.create_tenant("globex", owner="dave", by=ROOT)
    for headers in (AS_STRANGER, as_key):
        for body, tag in (({"value": "x"}, "*"), ({"wrong": 1}, "abc"), ({"value": 1}, '"-1"')):
            refused = await client.put(
                f"{ME}/compact:at", json=body, headers=headers | {"If-Match": tag}
            )
            assert (refused.status_code, refused.json()["detail"]["type"]) == (403, "forbidden")
        assert (await client.get(ME, headers=headers)).status_code == 403
    wrong_tenant = await client.get("/tenants/globex/me/settings", headers=as_key)
    assert wrong_tenant.status_code == 403, "a key is for its own tenant"


def test_the_document_names_the_persons_routes_with_a_body_and_an_if_match() -> None:
    document = openapi_document()
    paths = document["paths"]
    assert "get" in paths["/grantr/v1/tenants/{tenant}/me/settings"]
    put = paths["/grantr/v1/tenants/{tenant}/me/settings/{key}"]["put"]
    assert put["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/SettingChange"
    }
    assert any(p["name"] == "If-Match" for p in put["parameters"])
    assert not [p for p in put["parameters"] if p["name"] in ("user", "person")]
