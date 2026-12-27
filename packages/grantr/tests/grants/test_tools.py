"""The deployment's own tools (ADR-0021's amendment): in process, and made by no one."""

import pytest

from grantr.core import (
    DEPLOYMENT,
    TENANT,
    Granted,
    Invalid,
    MemberAdded,
    MemberRemoved,
    PasswordChanged,
    Resource,
    Revoked,
    ServicePrincipal,
    User,
)
from grantr.grants import Grants, Storage
from tests.grants.conftest import ALICE, ROOT

BOB = User(id="bob")
WORKSPACE = Resource(kind="workspace", workspace="w1")


async def last(grants: Grants, by: User) -> tuple[object, object]:
    entry = (await grants.audit("acme", by=by))[-1]
    return entry.by, entry.event


async def test_the_operator_role_is_handed_over_by_no_one(grants: Grants) -> None:
    entry = await grants.tool_grant_operator(BOB.id)
    assert entry.by is None
    assert isinstance(entry.event, Granted)
    with pytest.raises(Invalid, match="an operator already"):
        await grants.tool_grant_operator(BOB.id)
    entry = await grants.tool_revoke_operator(ROOT.id)
    assert entry.by is None
    assert isinstance(entry.event, Revoked)
    with pytest.raises(Invalid, match="isn't an operator"):
        await grants.tool_revoke_operator(ROOT.id)
    assert [entry.by for entry in await grants.audit(None, by=BOB)][-2:] == [None, None]


async def test_a_member_is_added_and_removed_by_no_one(grants: Grants) -> None:
    entry = await grants.tool_add_member("acme", BOB)
    assert entry.by is None
    assert isinstance(entry.event, MemberAdded)
    with pytest.raises(Invalid, match="a member already"):
        await grants.tool_add_member("acme", BOB)
    with pytest.raises(Invalid, match="there is no tenant nowhere"):
        await grants.tool_add_member("nowhere", BOB)
    entry = await grants.tool_remove_member("acme", BOB)
    assert entry.by is None
    assert isinstance(entry.event, MemberRemoved)
    with pytest.raises(Invalid, match="isn't a member"):
        await grants.tool_remove_member("acme", BOB)


async def test_the_applications_principal_is_no_member_for_the_tools_either(
    storage: Storage,
) -> None:
    application = ServicePrincipal(id="the-app")
    other = Grants(storage, application=application)
    with pytest.raises(Invalid, match="application's principal"):
        await other.tool_add_member("acme", application)


async def test_a_role_is_granted_and_revoked_by_no_one(grants: Grants) -> None:
    await grants.tool_add_member("acme", BOB)
    entry = await grants.tool_grant("acme", "editor", on=WORKSPACE, to=BOB)
    assert entry.by is None
    assert isinstance(entry.event, Granted)
    with pytest.raises(Invalid, match="holds editor there already"):
        await grants.tool_grant("acme", "editor", on=WORKSPACE, to=BOB)
    with pytest.raises(Invalid, match="isn't a member"):
        await grants.tool_grant("acme", "editor", on=WORKSPACE, to=User(id="carol"))
    entry = await grants.tool_revoke("acme", "editor", on=WORKSPACE, to=BOB)
    assert entry.by is None
    assert isinstance(entry.event, Revoked)
    with pytest.raises(Invalid, match="doesn't hold editor there"):
        await grants.tool_revoke("acme", "editor", on=WORKSPACE, to=BOB)


async def test_ownership_is_handed_over_and_the_last_owner_is_kept(grants: Grants) -> None:
    await grants.tool_add_member("acme", BOB)
    with pytest.raises(Invalid, match="owner"):
        await grants.tool_revoke("acme", "owner", on=TENANT, to=ALICE)
    with pytest.raises(Invalid, match="owner"):
        await grants.tool_remove_member("acme", ALICE)
    await grants.tool_grant("acme", "owner", on=TENANT, to=BOB)
    await grants.tool_revoke("acme", "owner", on=TENANT, to=ALICE)
    await grants.tool_remove_member("acme", ALICE)
    assert await last(grants, BOB) == (None, MemberRemoved(member=ALICE))


async def test_the_deployments_roles_are_not_the_tenants_to_grant(grants: Grants) -> None:
    with pytest.raises(Invalid, match="grant_operator"):
        await grants.tool_grant("acme", "operator", on=DEPLOYMENT, to=BOB)


async def test_a_changed_password_is_recorded_by_no_one_and_the_password_is_not(
    grants: Grants,
) -> None:
    entry = await grants.tool_record_password_changed(BOB.id)
    assert entry.by is None
    assert entry.tenant is None
    assert entry.event == PasswordChanged(user=BOB.id)
    assert "password" not in entry.event.model_dump_json().replace("password_changed", "")
