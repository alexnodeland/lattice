"""What artifactr asks of PostgreSQL for row-level security, where no PostgreSQL is configured.

The PostgreSQL tests run the same code against a database; these run it against a connection
that records what it is asked, so every run checks it.
"""

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import cast, override

import pytest
from sqlalchemy import Connection
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql import ClauseElement

from artifactr.sql.schema import _row_level_security

VERSIONS = Path(__file__).parents[2] / "src/artifactr/sql/migrations/versions"
MIGRATION = VERSIONS / "0006_row_level_security.py"
STARTED_BY = VERSIONS / "0007_started_by.py"
PRIVATE = VERSIONS / "0009_private_rows.py"

POLICIES = 11
"""How many policies the migration creates: one per table it names, frozen in it."""


class Recorder:
    """Stands in for a connection to PostgreSQL: it records each statement it is asked."""

    dialect = postgresql.dialect()

    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    @property
    def statements(self) -> list[str]:
        return [statement for statement, _ in self.calls]

    def execute(self, statement: object, parameters: object = None) -> object:
        self.calls.append((str(statement), parameters))
        return None


class Empty(Recorder):
    """A PostgreSQL whose tables hold nothing, which records each statement as it is sent."""

    @override
    def execute(self, statement: object, parameters: object = None) -> SimpleNamespace:
        assert isinstance(statement, ClauseElement)
        self.calls.append((str(statement.compile(dialect=self.dialect)), parameters))
        return SimpleNamespace(all=list)


def _migration(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch, path: Path = MIGRATION
) -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    op = SimpleNamespace(
        get_bind=lambda: recorder,
        execute=recorder.execute,
        add_column=lambda table, column: recorder.calls.append(
            (f"ADD {table}.{column.name}", None)
        ),
        drop_column=lambda table, column: recorder.calls.append((f"DROP {table}.{column}", None)),
        create_index=lambda name, table, *_, **__: recorder.calls.append(
            (f"CREATE INDEX {name} ON {table}", None)
        ),
        drop_index=lambda name, table: recorder.calls.append(
            (f"DROP INDEX {name} ON {table}", None)
        ),
    )
    monkeypatch.setattr(module, "op", op)
    return module


def test_create_schema_creates_the_policies_the_migrations_do(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migrated = Recorder()
    _migration(migrated, monkeypatch).upgrade()
    _migration(migrated, monkeypatch, PRIVATE).upgrade()
    created = Recorder()
    _row_level_security(cast("Connection", created))
    # What was said is a table of a later migration (0008), which makes its own tenant policy.
    said = [s for s in created.statements if "artifactr_said" in s and "_private" not in s]
    assert len(said) == 2
    kept = [s for s in created.statements if s not in said]
    policies = [s for s in migrated.statements if s.startswith(("CREATE POLICY", "ALTER TABLE"))]
    assert sorted(kept) == sorted(policies)


def test_the_private_migration_keeps_private_rows_to_their_person_and_deletes_to_keepers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    migration = _migration(recorder, monkeypatch, PRIVATE)
    migration.upgrade()
    added = [s for s in recorder.statements if s.startswith("ADD")]
    created = [s for s in recorder.statements if s.startswith("CREATE POLICY")]
    assert len(added) == len(migration.PRIVATE) + len(migration.ORIGIN)
    assert len(created) == len(migration.PRIVATE) + len(migration.KEEPS)
    private = [s for s in created if "AS RESTRICTIVE FOR ALL" in s]
    assert len(private) == len(migration.PRIVATE)
    assert all("current_setting('lattice.reader', true)" in s for s in private)
    assert all("current_setting('lattice.keeper', true) = 'on'" in s for s in private)
    assert all(s.count("private_to IS NULL") == 2 for s in private), "using, and with check"
    (kept,) = [s for s in created if "FOR DELETE" in s]
    assert "artifactr_revisions" in kept
    assert "USING (current_setting('lattice.keeper', true) = 'on')" in kept


class Holding(Recorder):
    """A PostgreSQL in which each table holds some number of private rows."""

    def __init__(self, private: int) -> None:
        super().__init__()
        self.private = private

    def scalar(self, statement: object) -> int:
        self.calls.append((str(statement), None))
        return self.private


def test_the_private_migration_looks_past_the_policies_and_refuses_while_a_row_is_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Holding(private=1)
    migration = _migration(recorder, monkeypatch, PRIVATE)
    with pytest.raises(RuntimeError, match="holds 1 private rows"):
        migration.downgrade()
    assert recorder.statements[0] == "SET LOCAL row_security = off", "before anything is read"
    assert not [s for s in recorder.statements if s.startswith(("DROP", "ALTER"))], (
        "it changed none"
    )


def test_the_private_migration_drops_its_policies_and_columns_when_no_row_is_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Holding(private=0)
    migration = _migration(recorder, monkeypatch, PRIVATE)
    migration.downgrade()
    dropped = [s for s in recorder.statements if s.startswith("DROP POLICY")]
    assert len(dropped) == len(migration.PRIVATE) + len(migration.KEEPS)
    columns = [s for s in recorder.statements if s.startswith("DROP artifactr")]
    assert len(columns) == len(migration.PRIVATE) + len(migration.ORIGIN)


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


def test_the_starters_are_read_past_the_policies_and_their_threads_held(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Empty()
    _migration(recorder, monkeypatch, STARTED_BY).upgrade()
    first, read = recorder.statements
    assert first == "SET LOCAL row_security = off", "before anything is read"
    assert read.endswith("FOR UPDATE OF artifactr_threads")
