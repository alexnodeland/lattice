"""What `setup-env` does, as a module: make `.env` from `.env.example`, keeping what is there.

`setup-env` is its command, and `setup`, which writes the published Compose file's folder, calls
the same functions, so a secret is made one way in both.
"""

from __future__ import annotations

import base64
import os
import secrets
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from _auth_keys import key_set, service_role_key, signed_by
from _env import LINE

LOCAL_HEADER = "# Local additions: keys that are not in .env.example."


def generate(spec: str, values: dict[str, str]) -> str:
    """Make a secret from a `generate:KIND[:PREFIX]` spec, with the values resolved so far."""
    _, kind, *rest = spec.split(":", 2)
    prefix = rest[0] if rest else ""
    if kind == "auth-keys":
        return key_set()
    if kind == "auth-service-role":
        if prefix not in values:
            raise SystemExit(f"setup-env: {spec!r} needs {prefix} earlier in the file")
        return service_role_key(values[prefix])
    if kind == "hex":
        return prefix + secrets.token_hex(32)
    if kind == "token":
        return prefix + secrets.token_urlsafe(32)
    if kind == "uuid":
        return prefix + str(uuid.uuid4())
    raise SystemExit(f"setup-env: unknown generator {spec!r}")


def stale(spec: str, value: str, values: dict[str, str]) -> bool:
    """Whether a kept value no longer matches the values it was made from: a service role's key
    signed with a key the key set no longer has."""
    if not spec.startswith("generate:auth-service-role:"):
        return False
    keys = values.get(spec.rsplit(":", 1)[1], "")
    return not signed_by(value, keys)


def derive(spec: str, values: dict[str, str]) -> str:
    """Compute a `basic-auth:USER_KEY:PASSWORD_KEY` value from other keys."""
    kind, *keys = spec.split(":")
    if kind != "basic-auth" or len(keys) != 2:
        raise SystemExit(f"setup-env: unknown derivation {spec!r}")
    missing = [key for key in keys if key not in values]
    if missing:
        raise SystemExit(f"setup-env: {spec!r} needs {', '.join(missing)} earlier in the file")
    user, password = (values[key] for key in keys)
    return base64.b64encode(f"{user}:{password}".encode()).decode()


@dataclass
class Resolved:
    """A `.env`'s lines, and which keys were added to it and which were made as secrets."""

    lines: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    generated: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines).rstrip() + "\n"


def resolve(example: str, existing: dict[str, str]) -> Resolved:
    """`.env.example`'s text with each key's value: the one in `existing`, or a new secret, or the
    example's own; then the keys of `existing` that the example doesn't have, at the end."""
    resolved: dict[str, str] = {}
    out = Resolved()
    for line in example.splitlines():
        match = LINE.match(line.strip())
        if not match:
            out.lines.append(line)
            continue
        key, template = match["key"], match["value"]
        if template.startswith("basic-auth:"):
            value = derive(template, resolved)
        elif key in existing and not stale(template, existing[key], resolved):
            value = existing[key]
        elif template.startswith("generate:"):
            value = generate(template, resolved)
            out.generated.append(key)
        else:
            value = template
        if key not in existing:
            out.added.append(key)
        resolved[key] = value
        out.lines.append(f"{key}={value}")
    extra = {key: value for key, value in existing.items() if key not in resolved}
    if extra:
        out.lines += ["", LOCAL_HEADER, *(f"{key}={value}" for key, value in extra.items())]
    return out


def write_private(path: Path, text: str) -> None:
    """Write a file for its owner alone (mode 0600), all or nothing.

    The text goes to a file of its own beside it, made 0600 as it is created and flushed to disk,
    and then takes the place of the file: an interruption leaves the old file, or the new, never
    half of one. Where `path` is a link, the file it points to is the one replaced.
    """
    target = path.resolve()
    temporary = target.with_name(f".{target.name}.{os.getpid()}.new")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
