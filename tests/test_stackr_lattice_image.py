"""stackr's `lattice` image (packages/stackr/deploy/lattice): what its build context holds and
what its Dockerfile does with it. The build itself is `moon run stackr:published`'s."""

import importlib
import importlib.machinery
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parents[1]
IMAGE = ROOT / "packages/stackr/deploy/lattice"
IGNORE = [
    line.strip()
    for line in (IMAGE / "Dockerfile.dockerignore").read_text().splitlines()
    if line.strip() and not line.startswith("#")
]
DOCKERFILE = (IMAGE / "Dockerfile").read_text()


def test_no_env_file_goes_into_the_context_but_the_examples() -> None:
    """The last pattern that matches a path wins, as Docker reads them: `packages/stackr` is let
    in whole, so what a machine's `make env` made there must be put out after it."""
    allowed = IGNORE.index("!packages/stackr")
    for pattern in ("**/.env", "**/.env.*"):
        assert IGNORE.index(pattern) > allowed, pattern
    for example in (
        "!packages/stackr/.env.example",
        "!packages/stackr/template/.env.example.jinja",
    ):
        assert IGNORE.index(example) > IGNORE.index("**/.env.*"), example


def test_the_built_uis_are_not_taken_from_the_checkout() -> None:
    assert "packages/portalr/src/portalr/static" in IGNORE


def test_every_base_image_and_tool_is_pinned_by_digest() -> None:
    for reference in re.findall(r"^(?:FROM|COPY --from=)\s*(?:--\S+\s+)?(\S+)", DOCKERFILE, re.M):
        if reference.startswith(("${", "render", "build", "setup-venv", "portal-ui", "/")):
            continue
        assert "@sha256:" in reference, reference
    assert "ARG PYTHON=python:3.12-slim-trixie@sha256:" in DOCKERFILE


def test_the_image_runs_as_a_user_that_is_not_root() -> None:
    assert re.search(r"^USER app$", DOCKERFILE, re.M)
    assert "useradd --no-create-home --uid 10001 app" in DOCKERFILE


def test_nothing_is_installed_but_what_uv_lock_pins() -> None:
    assert "uv export --frozen --all-packages --all-extras" in DOCKERFILE
    assert "--constraints /tmp/constraints.txt" in DOCKERFILE
    assert "verify.py /tmp/constraints.txt" in DOCKERFILE


# ── what the build runs: render-app, verify.py and image-archive ───────────────────────────────

SCRIPTS = ROOT / "packages/stackr/scripts"
sys.path.insert(0, str(SCRIPTS))
published = importlib.import_module("_published")


def load(path: Path) -> ModuleType:
    loader = importlib.machinery.SourceFileLoader(path.name.replace("-", "_"), str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


render_app = load(SCRIPTS / "render-app")
verify = load(IMAGE / "verify.py")


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Path:
    destination = tmp_path_factory.mktemp("render") / "lattice"
    render_app.render(destination, Path("/src/packages"))
    return destination


def test_the_application_is_the_one_the_templates_compose_file_draws(rendered: Path) -> None:
    """APP_ANSWERS (the image's) and APP_CONTEXT (compose.yaml's `app` service) are one
    application: the template, rendered with the answers, has the service the published file
    is made from."""
    compose = yaml.safe_load((rendered / "compose.yaml").read_text())
    assert compose["services"]["app"] == published.app_service(ROOT / "packages/stackr")


def test_the_application_has_the_portal_and_its_libraries_and_no_native_files(
    rendered: Path,
) -> None:
    answers = yaml.safe_load((rendered / ".copier-answers.yml").read_text())
    for key, value in published.APP_ANSWERS.items():
        assert answers[key] == value, key
    names = {path.name for path in (rendered / "src").iterdir()}
    assert names == {"lattice"}
    assert (rendered / "brand").is_dir()
    assert not (rendered / "src/lattice/files.py").exists()


def test_each_library_is_built_from_the_checkout_and_the_application_last(
    rendered: Path, tmp_path: Path
) -> None:
    built = render_app.paths(rendered)
    assert built[-1] == rendered
    assert {path.name for path in built[:-1]} == {
        "artifactr",
        "reflexr",
        "evalr",
        "grantr",
        "relayr",
        "portalr",
        "lattice-core",
    }
    for path, distribution in zip(
        built,
        [
            "artifactr_ai",
            "reflexr",
            "evalr",
            "grantr",
            "relayr_ai",
            "portalr",
            "lattice_core_ai",
            "lattice",
        ],
        strict=False,
    ):
        (tmp_path / f"{distribution}-1.0-py3-none-any.whl").touch()
        assert path
    lines = render_app.requirements(rendered, tmp_path)
    assert lines[-1] == f"lattice @ {(tmp_path / 'lattice-1.0-py3-none-any.whl').as_uri()}"
    assert f"portalr[sql] @ {(tmp_path / 'portalr-1.0-py3-none-any.whl').as_uri()}" in lines
    assert "uvicorn[standard]>=0.54" in lines
    assert not any("/src/packages" in line for line in lines)


def test_a_missing_or_doubled_wheel_stops_the_install(rendered: Path, tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="0 wheels of artifactr-ai"):
        render_app.requirements(rendered, tmp_path)
    for version in ("1", "2"):
        (tmp_path / f"artifactr_ai-{version}-py3-none-any.whl").touch()
    with pytest.raises(SystemExit, match="2 wheels of artifactr-ai"):
        render_app.requirements(rendered, tmp_path)


def test_the_commands_of_render_app(
    rendered: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(*arguments: str) -> int:
        sys.argv = ["render-app", *arguments]
        return int(render_app.main())

    assert run("render", str(rendered), "--libraries", "/src/packages") == 2
    assert "is there already" in capsys.readouterr().err
    assert run("paths", str(rendered)) == 0
    assert capsys.readouterr().out.splitlines()[-1] == str(rendered)
    fresh = tmp_path / "fresh"
    assert run("render", str(fresh), "--libraries", "/src/packages") == 0
    assert (fresh / "pyproject.toml").is_file()
    (tmp_path / "wheels").mkdir()
    for name in (
        "artifactr_ai",
        "reflexr",
        "evalr",
        "grantr",
        "relayr_ai",
        "portalr",
        "lattice_core_ai",
        "lattice",
    ):
        (tmp_path / "wheels" / f"{name}-1-py3-none-any.whl").touch()
    assert run("requirements", str(fresh), "--wheels", str(tmp_path / "wheels")) == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith("lattice @ file://")


CONSTRAINTS = """\
pydantic==2.13.5 ; python_full_version < '3.15'
pydantic==2.14.4 ; python_full_version >= '3.15'
httpx==0.28.1
"""
WHEELS = "/wheels"


def installed(**changes: Any) -> list[Any]:
    base = {
        name: verify.Installed(name, "1.0", f"file://{WHEELS}/{name}-1.0.whl", False)
        for name in sorted(verify.CHECKOUT)
    }
    base |= {
        "pydantic": verify.Installed("pydantic", "2.13.5", "", False),
        "httpx": verify.Installed("httpx", "0.28.1", "", False),
    }
    base |= changes
    return [dist for dist in base.values() if dist is not None]


def test_a_pin_is_the_one_whose_marker_this_interpreter_holds() -> None:
    assert verify.pins(CONSTRAINTS)["pydantic"] == (
        "2.13.5" if sys.version_info < (3, 15) else "2.14.4"
    )
    assert verify.pins(CONSTRAINTS, applies=True)["pydantic"] == "2.14.4"
    assert verify.pins(CONSTRAINTS, applies=False)["httpx"] == "0.28.1"
    assert "pydantic" not in verify.pins(CONSTRAINTS, applies=False)


def test_an_environment_of_the_pinned_versions_and_the_checkouts_wheels_is_fine() -> None:
    pinned = verify.pins(CONSTRAINTS, applies=False) | {"pydantic": "2.13.5"}
    assert verify.problems(installed(), pinned, WHEELS) == []


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        (
            {"pydantic": verify.Installed("pydantic", "2.14.4", "", False)},
            "pydantic is 2.14.4; uv.lock pins 2.13.5",
        ),
        (
            {"surprise": verify.Installed("surprise", "1", "", False)},
            "surprise 1 is installed, and uv.lock has no pin",
        ),
        (
            {"grantr": verify.Installed("grantr", "1.0", "https://pypi.org/grantr", False)},
            "grantr isn't a wheel of /wheels",
        ),
        (
            {"grantr": verify.Installed("grantr", "1.0", "file:///wheels/grantr.whl", True)},
            "grantr isn't a wheel of /wheels",
        ),
        ({"grantr": None}, "grantr isn't installed"),
    ],
)
def test_what_the_lock_does_not_allow_is_named(changes: dict[str, Any], said: str) -> None:
    pinned = {"pydantic": "2.13.5", "httpx": "0.28.1"}
    [problem] = verify.problems(installed(**changes), pinned, WHEELS)
    assert problem.startswith(said)


def test_verify_reads_this_environment_and_its_commands_exit_status(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    here = verify.environment()
    assert any(dist.name.lower() == "pytest" for dist in here)
    constraints = tmp_path / "constraints.txt"
    constraints.write_text("")
    monkeypatch.setattr(sys, "argv", ["verify.py", str(constraints)])
    assert verify.main() == 1
    assert "has no pin" in capsys.readouterr().err
    monkeypatch.setattr(verify, "environment", lambda: installed())
    constraints.write_text(CONSTRAINTS.replace("2.14.4", "2.13.5"))
    monkeypatch.setattr(sys, "argv", ["verify.py", str(constraints), WHEELS])
    assert verify.main() == 0


def archive(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(ROOT / "packages/stackr/deploy/image-archive"), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )


def test_lattice_is_published_as_lattice_and_stackrs_thin_images_as_stackr_dash_name() -> None:
    assert archive("--repository", "lattice", "ghcr.io/alexnodeland").stdout == (
        "ghcr.io/alexnodeland/lattice\n"
    )
    assert archive("--repository", "grafana", "localhost:5000").stdout == (
        "localhost:5000/stackr-grafana\n"
    )
    assert "lattice" in yaml.safe_load(archive("--list").stdout)


def test_each_image_has_its_own_description() -> None:
    assert "setup" in archive("--describe", "lattice").stdout
    assert archive("--describe", "litellm").stdout == "stackr's litellm, for its AWS recipe\n"


@pytest.mark.parametrize(
    "arguments",
    [
        ("--repository", "nothing", "p"),
        ("--repository", "lattice"),
        ("--describe", "nothing"),
        ("--describe", "lattice", "extra"),
    ],
)
def test_an_image_that_is_not_stackrs_or_a_missing_prefix_is_refused(
    arguments: tuple[str, ...],
) -> None:
    done = archive(*arguments)
    assert done.returncode == 2
    assert "takes one of stackr's images" in done.stderr
