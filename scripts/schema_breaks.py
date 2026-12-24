"""The breaks between two versions of a published schema, for scripts/breaks.py.

A package publishes its contracts as checked-in files in `packages/<name>/schemas/`: JSON Schemas
(`*.v1.json`), OpenAPI documents (`*.openapi.json`) and command catalogs (`*.commands.json`). A
file is one of those if it is a JSON object with `$schema`, `openapi` or `commands`; other files
there (fixtures, lists of data) aren't contracts and are skipped.

`diff(old, new)` returns what a client of `old` would no longer be able to rely on in `new`
(lattice ADR-0047):

- a property, a command, an OpenAPI path or one of its methods that was removed;
- a property that became required (a new required field, or an optional one made required);
- a `type` that no longer admits every type it did;
- an `enum` that no longer admits every value it did;
- a whole file that was removed.

Adding an optional property, a type, an enum value, a command or a path isn't a break. A new
required property in a response (`output_schema`, `responses`) isn't one either: the sender
adds it, and a reader that ignores unknown fields is unaffected. Unions (`anyOf`, `oneOf`) and
lists, such as an OpenAPI operation's parameters, aren't compared.
"""

from dataclasses import dataclass
from typing import Any, cast

# Mappings of a name to what it names, where a removed name is a break.
NAMED = frozenset({"properties", "commands", "paths"})
# An OpenAPI path's keys that are operations; its others (`parameters`, `summary`) aren't.
METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})
# Sent by the contract's owner: a new required field there breaks no reader.
OUTPUT = frozenset({"output_schema", "responses"})
# Values, not schemas: what is inside them is not compared.
OPAQUE = frozenset({"default", "examples", "example", "const", "description"})


@dataclass(frozen=True)
class Break:
    """One break: where it is in the document, what kind it is, and what changed."""

    path: str
    kind: str
    detail: str

    def __str__(self) -> str:
        return f"{self.path or '/'}: {self.kind}: {self.detail}"


def is_contract(document: object) -> bool:
    """Whether a file's parsed content is a published schema, an OpenAPI document or a catalog."""
    return isinstance(document, dict) and any(
        key in document for key in ("$schema", "openapi", "commands")
    )


def _obj(value: object) -> dict[str, Any] | None:
    """The value as a JSON object, if it is one."""
    return cast("dict[str, Any]", value) if isinstance(value, dict) else None


def _list(value: object) -> list[Any] | None:
    """The value as a JSON array, if it is one."""
    return cast("list[Any]", value) if isinstance(value, list) else None


def _types(value: object) -> set[str] | None:
    """The types a `type` keyword admits, or None if it isn't one (a property named type)."""
    if isinstance(value, str):
        return {value}
    items = _list(value)
    if items is not None and all(isinstance(item, str) for item in items):
        return set(items)
    return None


def _node(old: dict[str, Any], new: dict[str, Any], path: str, output: bool) -> list[Break]:
    """The breaks in one schema-like object, and everything inside it."""
    found: list[Break] = []
    old_types, new_types = _types(old.get("type")), _types(new.get("type"))
    if old_types is not None and new_types is not None:
        # Every integer is a number, so `number` still admits what `integer` did.
        admitted = new_types | {"integer"} if "number" in new_types else new_types
        dropped = ", ".join(sorted(old_types - admitted))
    else:
        dropped = ""
    if dropped:
        found.append(Break(path, "type narrowed", f"no longer admits {dropped}"))
    old_enum, new_enum = _list(old.get("enum")), _list(new.get("enum"))
    if old_enum is not None and new_enum is not None:
        gone = [str(value) for value in old_enum if value not in new_enum]
        if gone:
            found.append(Break(path, "enum narrowed", f"no longer admits {', '.join(gone)}"))
    new_required = _list(new.get("required"))
    if new_required is not None and not output:
        before = _list(old.get("required")) or []
        found.extend(
            Break(path, "required added", str(name)) for name in new_required if name not in before
        )
    for key in sorted((old.keys() & new.keys()) - OPAQUE):
        found.extend(_child(old[key], new[key], f"{path}/{key}", key, output))
    return found


def _child(old: object, new: object, path: str, key: str, output: bool) -> list[Break]:
    """The breaks under one key, if both versions have an object there."""
    before, after = _obj(old), _obj(new)
    if before is None or after is None:
        return []
    output = output or key in OUTPUT
    if key not in NAMED:
        return _node(before, after, path, output)
    found = [Break(path, f"{key} removed", name) for name in before if name not in after]
    for name in sorted(before.keys() & after.keys()):
        if key == "paths":
            gone = METHODS & (before[name].keys() - after[name].keys())
            found.extend(
                Break(f"{path}/{name}", "method removed", method) for method in sorted(gone)
            )
        found.extend(_child(before[name], after[name], f"{path}/{name}", "", output))
    return found


def diff(old: object, new: object) -> list[Break]:
    """The breaks from one parsed version of a published file to another."""
    before, after = _obj(old), _obj(new)
    if before is None or after is None or not is_contract(before):
        return []
    return _node(before, after, "", False)
