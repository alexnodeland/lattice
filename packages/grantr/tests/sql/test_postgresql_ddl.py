"""What grantr asks of PostgreSQL for row-level security, where no PostgreSQL is configured.

The PostgreSQL tests run the same code against a database; these run it against a connection
that records what it is asked, so every run checks it.
"""

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import cast

import pytest
from sqlalchemy import Connection
from sqlalchemy.dialects import postgresql

from grantr.sql.schema import _row_level_security

VERSIONS = Path(__file__).parents[2] / "src/grantr/sql/migrations/versions"
MIGRATION = VERSIONS / "0003_row_level_security.py"
CREATION = VERSIONS / "0005_tenant_creation_in_the_deployment_log.py"
INTEGRATIONS = VERSIONS / "0006_integrations.py"
SETTINGS = VERSIONS / "0007_settings.py"
APPROVALS = VERSIONS / "0008_approvals.py"
BINDINGS = VERSIONS / "0009_bindings.py"
CONNECTIONS = VERSIONS / "0010_connections.py"
PERSON_SETTINGS = VERSIONS / "0011_person_settings.py"

POLICIES = 10
"""How many policies the migration creates: one per table it names, frozen in it."""


class Recorder:
    """Stands in for a connection to PostgreSQL: it records each statement it is asked."""

    def __init__(self, dialect: object | None = None) -> None:
        self.dialect = dialect or postgresql.dialect()
        self.calls: list[tuple[str, object]] = []

    @property
    def statements(self) -> list[str]:
        return [statement for statement, _ in self.calls]

    def execute(self, statement: object, parameters: object = None) -> None:
        self.calls.append((str(statement), parameters))

    def create_table(self, name: str, *columns: object) -> None:
        self.calls.append((f"CREATE TABLE {name}", columns))

    def drop_table(self, name: str) -> None:
        self.calls.append((f"DROP TABLE {name}", None))

    def create_index(self, name: str, table: str, columns: list[str]) -> None:
        self.calls.append((f"CREATE INDEX {name} ON {table} ({', '.join(columns)})", None))


def _migration(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch, path: Path = MIGRATION
) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"migration_{path.stem}", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    op = SimpleNamespace(
        get_bind=lambda: recorder,
        execute=recorder.execute,
        create_table=recorder.create_table,
        drop_table=recorder.drop_table,
        create_index=recorder.create_index,
        f=str,
    )
    monkeypatch.setattr(module, "op", op)
    return module


def test_create_schema_creates_the_policies_the_migration_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migrated = Recorder()
    for path in (
        MIGRATION,
        CREATION,
        INTEGRATIONS,
        SETTINGS,
        APPROVALS,
        BINDINGS,
        CONNECTIONS,
        PERSON_SETTINGS,
    ):
        _migration(migrated, monkeypatch, path).upgrade()
    created = Recorder()
    _row_level_security(cast("Connection", created))
    made = ("CREATE TABLE", "CREATE INDEX")
    policies = [s for s in migrated.statements if not s.startswith(made)]
    assert sorted(created.statements) == sorted(policies)


def test_the_migration_creates_and_drops_the_policies(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = Recorder()
    migration = _migration(recorder, monkeypatch)
    migration.upgrade()
    created = [s for s in recorder.statements if s.startswith("CREATE POLICY")]
    enabled = [s for s in recorder.statements if s.endswith("ENABLE ROW LEVEL SECURITY")]
    assert (len(created), len(enabled)) == (POLICIES, len(migration.TABLES))
    recorder.calls.clear()
    migration.downgrade()
    dropped = [s for s in recorder.statements if s.startswith("DROP POLICY")]
    disabled = [s for s in recorder.statements if s.endswith("DISABLE ROW LEVEL SECURITY")]
    assert (len(dropped), len(disabled)) == (POLICIES, len(migration.TABLES))


def test_the_creation_migration_adds_and_drops_one_insert_only_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    migration = _migration(recorder, monkeypatch, CREATION)
    migration.upgrade()
    [policy] = recorder.statements
    assert policy.startswith(
        "CREATE POLICY grantr_audit_tenant_creation ON grantr_audit FOR INSERT"
    )
    assert "tenant_id = '~deployment'" in policy
    assert "current_setting('lattice.tenant_id', true) <> ''" in policy, "a tenant is named"
    assert "event_type = 'deployment_tenant_created'" in policy
    assert "= current_setting('lattice.tenant_id', true)" in policy, "of the transaction's tenant"
    recorder.calls.clear()
    migration.downgrade()
    assert recorder.statements == ["DROP POLICY grantr_audit_tenant_creation ON grantr_audit"]


def test_the_creation_migration_does_nothing_off_postgresql(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder(SimpleNamespace(name="sqlite"))
    migration = _migration(recorder, monkeypatch, CREATION)
    migration.upgrade()
    migration.downgrade()
    assert recorder.calls == []


def test_the_integrations_migration_keeps_its_table_to_its_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    migration = _migration(recorder, monkeypatch, INTEGRATIONS)
    migration.upgrade()
    assert recorder.statements == [
        "CREATE TABLE grantr_integrations",
        "ALTER TABLE grantr_integrations ENABLE ROW LEVEL SECURITY",
        "CREATE POLICY grantr_integrations_tenant ON grantr_integrations"
        " USING (tenant_id = current_setting('lattice.tenant_id', true))"
        " WITH CHECK (tenant_id = current_setting('lattice.tenant_id', true))",
    ]
    recorder.calls.clear()
    migration.downgrade()
    assert recorder.statements == ["DROP TABLE grantr_integrations"], "its policy goes with it"


def test_the_integrations_migration_makes_only_the_table_off_postgresql(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder(SimpleNamespace(name="sqlite"))
    _migration(recorder, monkeypatch, INTEGRATIONS).upgrade()
    assert recorder.statements == ["CREATE TABLE grantr_integrations"]


def test_the_settings_migration_keeps_its_table_to_its_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    migration = _migration(recorder, monkeypatch, SETTINGS)
    migration.upgrade()
    assert recorder.statements == [
        "CREATE TABLE grantr_settings",
        "ALTER TABLE grantr_settings ENABLE ROW LEVEL SECURITY",
        "CREATE POLICY grantr_settings_tenant ON grantr_settings"
        " USING (tenant_id = current_setting('lattice.tenant_id', true))"
        " WITH CHECK (tenant_id = current_setting('lattice.tenant_id', true))",
    ]
    recorder.calls.clear()
    migration.downgrade()
    assert recorder.statements == ["DROP TABLE grantr_settings"], "its policy goes with it"
    recorder = Recorder(SimpleNamespace(name="sqlite"))
    _migration(recorder, monkeypatch, SETTINGS).upgrade()
    assert recorder.statements == ["CREATE TABLE grantr_settings"]


def test_the_approvals_migration_keeps_its_table_to_its_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    migration = _migration(recorder, monkeypatch, APPROVALS)
    migration.upgrade()
    assert recorder.statements == [
        "CREATE TABLE grantr_approvals",
        "CREATE INDEX ix_grantr_approvals_state ON grantr_approvals (tenant_id, state, workspace)",
        "ALTER TABLE grantr_approvals ENABLE ROW LEVEL SECURITY",
        "CREATE POLICY grantr_approvals_tenant ON grantr_approvals"
        " USING (tenant_id = current_setting('lattice.tenant_id', true))"
        " WITH CHECK (tenant_id = current_setting('lattice.tenant_id', true))",
    ]
    recorder.calls.clear()
    migration.downgrade()
    assert recorder.statements == ["DROP TABLE grantr_approvals"], "its policy goes with it"
    recorder = Recorder(SimpleNamespace(name="sqlite"))
    _migration(recorder, monkeypatch, APPROVALS).upgrade()
    assert recorder.statements == [
        "CREATE TABLE grantr_approvals",
        "CREATE INDEX ix_grantr_approvals_state ON grantr_approvals (tenant_id, state, workspace)",
    ]
