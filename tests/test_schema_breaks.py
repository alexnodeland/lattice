"""The schema half of scripts/breaks.py (scripts/schema_breaks.py, lattice ADR-0047): fixture
pairs of one schema before and after a change, and the same compared in a repository of its own
with a release tag."""

import json
import subprocess
from pathlib import Path

import breaks
import pytest
import schema_breaks as sb

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "schema_breaks"


def load(name: str) -> object:
    return json.loads((FIXTURES / f"{name}.json").read_text())


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        ("removed-property", ["/properties: properties removed: note"]),
        ("removed-nested-property", ["/properties/nested/properties: properties removed: x"]),
        ("new-required", ["/: required added: extra"]),
        ("optional-made-required", ["/: required added: note"]),
        ("narrowed-type", ["/properties/note: type narrowed: no longer admits null"]),
        ("narrowed-enum", ["/properties/kind: enum narrowed: no longer admits b"]),
    ],
)
def test_a_break_is_found(after: str, expected: list[str]) -> None:
    assert [str(item) for item in sb.diff(load("base"), load(after))] == expected


@pytest.mark.parametrize("after", ["base", "added-optional", "widened", "property-named-type"])
def test_a_compatible_change_is_not_a_break(after: str) -> None:
    assert sb.diff(load("base"), load(after)) == []


def test_a_new_required_field_in_a_response_is_not_a_break() -> None:
    old = {"commands": {"a.b": {"output_schema": {"properties": {"x": {}}, "required": []}}}}
    new = {"commands": {"a.b": {"output_schema": {"properties": {"x": {}}, "required": ["x"]}}}}
    assert sb.diff(old, new) == []
    moved = {"commands": {"a.b": {"input_schema": {"properties": {"x": {}}, "required": ["x"]}}}}
    older = {"commands": {"a.b": {"input_schema": {"properties": {"x": {}}}}}}
    assert [str(item) for item in sb.diff(older, moved)] == [
        "/commands/a.b/input_schema: required added: x"
    ]


def test_a_removed_command_and_path_are_breaks() -> None:
    assert [
        str(item) for item in sb.diff({"commands": {"a": {}, "b": {}}}, {"commands": {"a": {}}})
    ] == ["/commands: commands removed: b"]
    old = {"openapi": "3.1.0", "paths": {"/a": {}, "/b": {}}}
    assert [str(item) for item in sb.diff(old, {"openapi": "3.1.0", "paths": {"/a": {}}})] == [
        "/paths: paths removed: /b"
    ]


def test_a_removed_method_is_a_break_and_a_paths_other_keys_are_not() -> None:
    old = {"openapi": "3.1.0", "paths": {"/a": {"get": {}, "post": {}, "summary": "A"}}}
    new = {"openapi": "3.1.0", "paths": {"/a": {"get": {}, "put": {}}}}
    assert [str(item) for item in sb.diff(old, new)] == ["/paths//a: method removed: post"]


def test_what_is_not_a_contract_is_not_compared() -> None:
    assert sb.diff([1, 2], [1]) == []
    assert sb.diff({"base": {"type": "a"}}, {"base": {"type": "b"}}) == []
    assert sb.diff({"$schema": "x"}, [1]) == []


def test_values_and_unions_are_not_compared() -> None:
    old = {
        "$schema": "x",
        "default": {"type": "a"},
        "anyOf": [{"type": "string"}],
        "type": "string",
    }
    new = {"$schema": "x", "default": {"type": "b"}, "anyOf": [{"type": "integer"}], "type": 1}
    assert sb.diff(old, new) == []


def test_a_break_prints_where_it_is() -> None:
    assert str(sb.Break("", "k", "d")) == "/: k: d"


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


def write(root: Path, name: str, document: object) -> None:
    path = root / "packages" / "p" / "schemas" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository whose package p has released with two contracts and a data file."""
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, "p.v1.json", load("base"))
    write(tmp_path, "gone.v1.json", load("base"))
    write(tmp_path, "data.json", ["not", "a", "contract"])
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "release")
    git(tmp_path, "tag", "p-v1.0.0")
    monkeypatch.setattr(breaks, "ROOT", tmp_path)
    return tmp_path


def test_a_package_without_a_release_has_no_baseline(repo: Path) -> None:
    git(repo, "tag", "-d", "p-v1.0.0")
    write(repo, "p.v1.json", load("removed-property"))
    assert breaks._schemas_added("p", "main") == []


def test_the_working_tree_answers_for_the_breaks_it_adds(repo: Path) -> None:
    write(repo, "p.v1.json", load("removed-property"))
    (repo / "packages" / "p" / "schemas" / "gone.v1.json").unlink()
    write(repo, "new.v1.json", load("removed-property"))
    (repo / "packages" / "p" / "schemas" / "data.json").write_text("[]")
    assert sorted(breaks._schemas_added("p", "main")) == [
        (
            "packages/p/schemas/gone.v1.json",
            "packages/p/schemas/gone.v1.json: the file was removed",
        ),
        (
            "packages/p/schemas/p.v1.json",
            "packages/p/schemas/p.v1.json: /properties: properties removed: note",
        ),
    ]


def test_a_break_the_base_already_has_is_not_the_changes(repo: Path) -> None:
    write(repo, "p.v1.json", load("removed-property"))
    git(repo, "commit", "-qam", "break")
    assert breaks._schemas_added("p", "main") == []
    write(repo, "p.v1.json", load("new-required"))
    assert [text for _, text in breaks._schemas_added("p", "main")] == [
        "packages/p/schemas/p.v1.json: /: required added: extra"
    ]


def test_a_file_the_base_removed_is_new_to_the_base(repo: Path) -> None:
    (repo / "packages" / "p" / "schemas" / "gone.v1.json").unlink()
    git(repo, "commit", "-qam", "remove")
    assert breaks._schemas_added("p", "main") == []


def test_integer_widened_to_number_is_not_a_break_but_the_reverse_is() -> None:
    integer, number = (
        {"$schema": "s", "properties": {"n": {"type": "integer"}}},
        {"$schema": "s", "properties": {"n": {"type": "number"}}},
    )
    assert sb.diff(integer, number) == []
    assert [str(item) for item in sb.diff(number, integer)] == [
        "/properties/n: type narrowed: no longer admits number"
    ]
