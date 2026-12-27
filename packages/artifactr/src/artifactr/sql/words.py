"""What a database does to the text of what was said, to find it by its words (ADR-0121).

PostgreSQL keeps a ``words`` column beside each row: its text in lower case, cut into letters and
digits and without the marks that accent a letter, as a ``tsvector`` of the ``simple``
configuration (no language is known, so no stemming). SQLite's FTS5 does the same with
``unicode61 remove_diacritics 2``. :func:`artifactr.core.words_of` cuts a query the same way.

The DDL is here for the models; the migration that creates it keeps its own copy, since a
migration is a snapshot, and a test holds the two to the same.
"""

from typing import Final

from artifactr.core import accents

__all__ = [
    "FTS_CREATE",
    "FTS_DROP",
    "FTS_TRIGGER",
    "POSTGRES_WORDS",
    "postgres_words",
]

NAME: Final = "artifactr_said"
FTS: Final = "artifactr_said_fts"


def postgres_words() -> str:
    """The expression of the ``words`` column: the text's words, as ``simple`` lexemes."""
    letters, plain = accents()
    return (
        "to_tsvector('simple', translate(lower(regexp_replace(text, '[^[:alnum:]]+', ' ', 'g')), "
        f"'{letters}', '{plain}'))"
    )


POSTGRES_WORDS: Final = "words"
"""The column PostgreSQL's search reads."""

FTS_CREATE: Final = (
    f"CREATE VIRTUAL TABLE {FTS} USING fts5("
    "tenant_id UNINDEXED, workspace_id UNINDEXED, thread_id UNINDEXED, seq UNINDEXED, text, "
    "tokenize = 'unicode61 remove_diacritics 2')"
)
"""SQLite's index of the words: it keeps the text and the key of each row, apart from the table's
own, so that nothing depends on a row's number staying put."""

FTS_TRIGGER: Final = (
    f"CREATE TRIGGER {FTS}_insert AFTER INSERT ON {NAME} BEGIN "
    f"INSERT INTO {FTS} (tenant_id, workspace_id, thread_id, seq, text) "
    "VALUES (new.tenant_id, new.workspace_id, new.thread_id, new.seq, new.text); END"
)

FTS_DROP: Final = f"DROP TABLE IF EXISTS {FTS}"
