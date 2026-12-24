"""The layering in codr's architecture, enforced (lattice ADR-0048, RFC-0015, Decision C1).

codr reaches the libraries only through lattice-core and the registry: it never imports artifactr,
reflexr or any other library. `codr.sandbox` is importable without the rest of codr, so it imports
nothing else of it. The checks run over `src/codr`, and again over small trees that break each
rule, to show that they fail.
"""

import ast
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "src" / "codr"

LIBRARIES = {"artifactr", "reflexr", "evalr", "relayr", "grantr", "portalr", "portr", "stackr"}
"""What codr never imports."""

ALLOWED = {"lattice_core"}
"""The third-party modules codr may import: its one dependency, until adapters add extras."""


def imports(path: Path) -> set[str]:
    """Every module a file imports, absolute, as `codr` is imported by."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path}: import codr's modules by their absolute names"
            if node.module:
                found.add(node.module)
    return found


def within(name: str, package: str) -> bool:
    """Whether a module is the package or inside it."""
    return name == package or name.startswith(f"{package}.")


def breaks(root: Path) -> list[str]:
    """What the package at `root` imports that the layering forbids."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        in_sandbox = relative.parts[0] in {"sandbox", "sandbox.py"}
        for module in sorted(imports(path)):
            top = module.split(".")[0]
            where = f"{relative} imports {module}"
            if top in sys.stdlib_module_names:
                continue
            if top in LIBRARIES:
                found.append(f"{where}: codr imports no library")
            elif top == "codr":
                if in_sandbox and not within(module, "codr.sandbox"):
                    found.append(f"{where}: codr.sandbox imports nothing else of codr")
            elif top not in ALLOWED:
                found.append(f"{where}: not a dependency of codr")
    return found


def test_codr_imports_no_library_and_only_its_dependency() -> None:
    assert list(SRC.rglob("*.py")), "codr has no modules"
    assert breaks(SRC) == []


def test_a_library_import_is_a_break(tmp_path: Path) -> None:
    (tmp_path / "sessions.py").write_text("import artifactr\nfrom reflexr.rules import Rule\n")
    assert breaks(tmp_path) == [
        "sessions.py imports artifactr: codr imports no library",
        "sessions.py imports reflexr.rules: codr imports no library",
    ]


def test_an_undeclared_third_party_import_is_a_break(tmp_path: Path) -> None:
    (tmp_path / "sessions.py").write_text("import httpx\n")
    assert breaks(tmp_path) == ["sessions.py imports httpx: not a dependency of codr"]


def test_sandbox_imports_nothing_else_of_codr(tmp_path: Path) -> None:
    (tmp_path / "sandbox").mkdir()
    (tmp_path / "sandbox" / "__init__.py").write_text(
        "from codr.sandbox.models import Image\nfrom codr.forge import Forge\nimport codr\n"
    )
    (tmp_path / "forge.py").write_text("from codr.sandbox import Image\n")
    assert breaks(tmp_path) == [
        "sandbox/__init__.py imports codr: codr.sandbox imports nothing else of codr",
        "sandbox/__init__.py imports codr.forge: codr.sandbox imports nothing else of codr",
    ]


def test_the_rest_of_codr_may_import_sandbox_and_lattice_core(tmp_path: Path) -> None:
    (tmp_path / "sessions.py").write_text(
        "import json\nfrom codr.sandbox import Image\nfrom lattice_core.commands import Command\n"
    )
    assert breaks(tmp_path) == []


def test_a_relative_import_is_refused(tmp_path: Path) -> None:
    (tmp_path / "sessions.py").write_text("from . import forge\n")
    with pytest.raises(AssertionError, match="absolute names"):
        breaks(tmp_path)
