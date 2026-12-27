"""The statements a search sends, checked where no PostgreSQL is configured (ADR-0121)."""

import pytest
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import create_async_engine

from artifactr.sql.storage import SqlStorage, _postgres, _query, _sqlite, _sqlite_functions
from artifactr.workspace.reader import Seen


@pytest.mark.parametrize(
    ("dialect", "words", "query"),
    [
        ("postgresql", ["launch"], "'launch':*"),
        ("postgresql", ["the", "launch"], "'the' & 'launch':*"),
        ("sqlite", ["launch"], '"launch"*'),
        ("sqlite", ["the", "launch"], '"the" "launch"*'),
    ],
)
def test_a_query_is_its_words_quoted_with_the_last_as_a_beginning(
    dialect: str, words: list[str], query: str
) -> None:
    assert _query(words, dialect) == query


@pytest.mark.parametrize("after", [False, True])
def test_the_postgresql_page_is_ranked_in_the_thread_and_keyed_after_the_last_hit(
    *, after: bool
) -> None:
    sql = str(_postgres(after, Seen()).compile(dialect=postgresql.dialect()))
    assert "ts_rank(words, to_tsquery('simple', %(query)s), 2)::float8" in sql
    assert "thread_id = %(thread)s" in sql
    assert "ORDER BY score DESC, seq DESC" in sql
    assert ("score = %(after_score)s AND seq < %(after_seq)s" in sql) is after


@pytest.mark.parametrize("after", [False, True])
def test_the_sqlite_page_is_ranked_in_the_thread_and_keyed_after_the_last_hit(
    *, after: bool
) -> None:
    sql = str(_sqlite(after, Seen()).compile(dialect=sqlite.dialect()))
    assert "artifactr_score(f.text, ?)" in sql
    assert "bm25" not in sql, "it depends on every row in the database"
    assert "ORDER BY score DESC, seq DESC" in sql
    assert ("score = ? AND seq < ?" in sql) is after


@pytest.mark.parametrize(
    ("url", "functions"),
    [("sqlite+aiosqlite://", True), ("postgresql+asyncpg://nobody@localhost/none", False)],
)
def test_only_sqlite_is_given_the_functions_it_scores_and_lowers_with(
    url: str, *, functions: bool
) -> None:
    engine = create_async_engine(url)
    SqlStorage(engine)
    # The pool's own listeners: `event.contains` goes by `id()`, which a pool that is gone leaves
    # to the next one.
    listeners = list(engine.sync_engine.pool.dispatch.checkout)
    assert (_sqlite_functions in listeners) is functions


@pytest.mark.parametrize("dialect", ["postgresql", "sqlite"])
@pytest.mark.parametrize("seen", [Seen(), Seen(person="alice"), Seen(everyone=True)])
def test_the_ranked_page_is_kept_to_what_the_reader_reads_and_to_its_limit(
    dialect: str, seen: Seen
) -> None:
    ranked = _postgres(False, seen) if dialect == "postgresql" else _sqlite(False, seen)
    sql = str(ranked)
    column = "private_to" if dialect == "postgresql" else "s.private_to"
    assert sql.endswith("LIMIT :limit")
    if seen.everyone:
        assert "private_to" not in sql, "a keeper is shown every row"
        assert ":reader" not in sql
    elif seen.person is None:
        assert f" AND {column} IS NULL" in sql
        assert ":reader" not in sql
    else:
        assert f" AND ({column} IS NULL OR {column} = :reader)" in sql
