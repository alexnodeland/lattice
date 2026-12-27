"""stackr's `lattice` image (packages/stackr/deploy/lattice): what its build context holds and
what its Dockerfile does with it. The build itself is `moon run stackr:published`'s."""

import importlib
import importlib.machinery
import importlib.util
import os
import platform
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


def pattern_regex(pattern: str) -> re.Pattern[str]:
    """A .dockerignore pattern as Docker reads it: `**` crosses folders, `*` and `?` don't."""
    out, index = "", 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out, index = out + "(?:.*/)?", index + 3
        elif pattern.startswith("**", index):
            out, index = out + ".*", index + 2
        elif pattern[index] == "*":
            out, index = out + "[^/]*", index + 1
        elif pattern[index] == "?":
            out, index = out + "[^/]", index + 1
        else:
            out, index = out + re.escape(pattern[index]), index + 1
    return re.compile(out + "$")


def in_the_context(path: str) -> bool:
    """Whether the build context holds a file: the last pattern that matches it, or a folder it is
    in, decides, and `!` lets it in."""
    parts = path.split("/")
    parents = ["/".join(parts[: n + 1]) for n in range(len(parts))]
    inside = True
    for line in IGNORE:
        let, pattern = (True, line[1:]) if line.startswith("!") else (False, line)
        if any(pattern_regex(pattern).match(parent) for parent in parents):
            inside = let
    return inside


@pytest.mark.parametrize(
    "planted",
    [
        "packages/stackr/app.env",
        "packages/stackr/prod.env",
        "packages/stackr/.env",
        "packages/stackr/.env.local",
        "packages/stackr/scripts/.env",
        "packages/stackr/deploy/server.pem",
        "packages/stackr/deploy/caddy/tls.key",
        "packages/stackr/template/id_rsa",
        "packages/stackr/trackers/.npmrc",
        "packages/stackr/scripts/credentials.json",
        "packages/stackr/template/.pypirc",
        "packages/portalr/web/app/.npmrc",
        "packages/grantr/prod.env",
        "app.env",
        "packages/stackr/deploy/host/.envrc",
        "packages/stackr/deploy/host/.env~",
        "packages/stackr/deploy/host/service-account.json",
        "packages/stackr/deploy/host/service-account-prod.json",
        "packages/stackr/deploy/host/token",
        "packages/stackr/deploy/host/token.txt",
        "packages/stackr/deploy/host/token.json",
        "packages/stackr/deploy/host/ci.token",
        "packages/stackr/deploy/host/secrets.yaml",
        "packages/stackr/deploy/host/secrets.yml",
        "packages/stackr/deploy/postgres/dump.sql",
        "packages/stackr/deploy/postgres/backup.sql.gz",
        "packages/stackr/deploy/postgres/lattice.dump",
        "packages/stackr/deploy/terraform.tfstate",
        "packages/stackr/deploy/prod.tfvars",
    ],
)
def test_what_a_person_leaves_in_a_checkout_does_not_go_into_the_image(planted: str) -> None:
    assert not in_the_context(planted)


def test_the_files_setup_and_the_template_read_are_in_the_context() -> None:
    tracked = subprocess.run(
        ["git", "ls-files", "packages/stackr"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    left_out = [path for path in tracked if not in_the_context(path)]
    # What the image doesn't hold, by decision: the AWS recipe, the workers, Supabase's files, and
    # the repository's own tooling and notes beside the package. Every other tracked file is in.
    by_decision = ("deploy/aws/", "workers/", "supabase/")
    beside = {".shellcheckrc", ".yamllint.yaml", "AGENTS.md", "CHANGELOG.md", "LICENSE"} | {
        "Makefile",
        "README.md",
        "moon.yml",
    }
    assert [
        path
        for path in left_out
        if not any(f"stackr/{part}" in path for part in by_decision)
        and path.removeprefix("packages/stackr/") not in beside
    ] == []


def test_the_built_uis_are_not_taken_from_the_checkout() -> None:
    assert "packages/portalr/src/portalr/static" in IGNORE


def test_every_base_image_and_tool_is_pinned_by_digest() -> None:
    for reference in re.findall(r"^(?:FROM|COPY --from=)\s*(?:--\S+\s+)?(\S+)", DOCKERFILE, re.M):
        if reference.startswith(("${", "render", "build", "setup-venv", "portal-ui", "/")):
            continue
        assert "@sha256:" in reference, reference
    assert re.search(r"ARG PYTHON=python:3\.12\.\d+-slim-trixie@sha256:", DOCKERFILE)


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


BAD_GATEWAY = (
    "ERROR: unexpected status from HEAD request to "
    "https://registry-1.docker.io/v2/docker/dockerfile/manifests/sha256:572c: 502 Bad Gateway"
)


def built(tmp_path: Path, failures: int, says: str) -> tuple[int, int, list[str]]:
    """Run deploy/image-archive for one image with a stand-in for docker whose build says this and
    fails so many times, and one for sleep: its exit status, how many builds it asked for, and how
    long it waited between them."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(
        f"""#!/bin/sh
[ "$2" = build ] || exit 0
echo build >> {tmp_path}/builds
[ "$(wc -l < {tmp_path}/builds)" -le {failures} ] || exit 0
echo '{says}' >&2
exit 1
"""
    )
    (bin_ / "sleep").write_text(f'#!/bin/sh\necho "$1" >> {tmp_path}/waits\n')
    for tool in bin_.iterdir():
        tool.chmod(0o755)
    (tmp_path / "waits").touch()
    arch = "amd64" if platform.machine() == "x86_64" else "arm64"
    done = subprocess.run(
        [
            str(ROOT / "packages/stackr/deploy/image-archive"),
            arch,
            "1.2.3",
            str(tmp_path / "out"),
            "grafana",
        ],
        env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert failures == 0 or says in done.stderr, "what the build said is still read in the log"
    builds = len((tmp_path / "builds").read_text().splitlines())
    return done.returncode, builds, (tmp_path / "waits").read_text().splitlines()


@pytest.mark.parametrize(
    ("failures", "says", "ends"),
    [
        (0, "", (0, 1, [])),
        (1, BAD_GATEWAY, (0, 2, ["15"])),
        (2, "curl: (22) The requested URL returned error: 503", (0, 3, ["15", "60"])),
        (2, "net/http: TLS handshake timeout", (0, 3, ["15", "60"])),
        (3, BAD_GATEWAY, (1, 3, ["15", "60"])),
        (1, "ERROR: process /bin/sh -c false did not complete: exit code: 1", (1, 1, [])),
        (1, "ERROR: unexpected status from HEAD request: 404 Not Found", (1, 1, [])),
    ],
    ids=["at once", "a 502", "a 503 twice", "a timeout", "always", "its own", "not there"],
)
def test_a_build_that_a_registry_didnt_answer_is_tried_again_and_no_other(
    tmp_path: Path, failures: int, says: str, ends: tuple[int, int, list[str]]
) -> None:
    assert built(tmp_path, failures, says) == ends


def publish(tmp_path: Path, image: str, version: str) -> list[str]:
    """Run deploy/publish-image with stand-ins for skopeo and docker, which write down what they
    are asked, and return the tags it gives the joined image."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    (bin_ / "skopeo").write_text(
        "#!/bin/sh\n"
        'while [ $# -gt 0 ]; do [ "$1" = --digestfile ] && echo sha256:abc > "$2"; shift; done\n'
    )
    (bin_ / "docker").write_text(
        f'#!/bin/sh\necho "$@" >> {tmp_path}/docker\n[ "$2" = imagetools ] && [ "$3" = inspect ]'
        " && echo sha256:def\nexit 0\n"
    )
    for tool in bin_.iterdir():
        tool.chmod(0o755)
    (tmp_path / "docker").unlink(missing_ok=True)
    done = subprocess.run(
        [
            str(ROOT / "packages" / "stackr" / "deploy" / "publish-image"),
            image,
            version,
            "reg/x",
            str(tmp_path),
        ],
        env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    created = next(
        line for line in (tmp_path / "docker").read_text().splitlines() if " create " in line
    )
    return re.findall(r"--tag (\S+)", created)


def test_a_release_of_lattice_is_also_latest_so_the_name_alone_pulls(tmp_path: Path) -> None:
    assert publish(tmp_path, "lattice", "1.2.3") == ["reg/x:1.2.3", "reg/x:latest"]


def test_a_prerelease_and_the_thin_images_are_not_latest(tmp_path: Path) -> None:
    assert publish(tmp_path, "lattice", "1.2.3-rc.1") == ["reg/x:1.2.3-rc.1"]
    assert publish(tmp_path, "grafana", "1.2.3") == ["reg/x:1.2.3"]


def test_a_change_to_the_install_guide_runs_the_install_job() -> None:
    """The guide's commands are the ones `check-published` runs: moon's `install` and `published`
    tasks share their inputs, and the page is one."""
    tasks = yaml.safe_load((ROOT / "packages/stackr/moon.yml").read_text())["tasks"]
    for task in ("install", "published"):
        assert "/docs/stackr/guides/install.md" in tasks[task]["inputs"], task


# ── what check-published gives Tempo, and what Tempo is told ───────────────────────────────────


def test_tempo_is_told_to_collect_below_the_limit_the_check_gives_it() -> None:
    check_published = load(SCRIPTS / "check-published")
    compose = published.generate(ROOT / "packages/stackr").compose
    told = compose["services"]["tempo"]["environment"]["GOMEMLIMIT"]
    assert told == "${TEMPO_GOMEMLIMIT:-400MiB}"
    limit = int(check_published.MEMORY["tempo"].removesuffix("m"))
    assert limit > 400 * 1.5, "room above what it is told, for what Go's collector leaves"
    assert "tempo" in check_published.MEMORY, "its own entry, not the 512m of every other service"


def test_no_mode_of_the_image_is_one_the_builder_has_to_read() -> None:
    """GitHub's builder took the capital X of `--chmod=a=rX` as nothing, which left folders nobody
    could enter, so `setup` couldn't read its own scripts. A `chmod` that runs in a stage
    doesn't depend on which BuildKit builds."""
    assert not re.findall(r"--chmod=[a-z]", DOCKERFILE)


def test_the_build_itself_reads_every_file_as_the_user_the_image_runs_as() -> None:
    lines = DOCKERFILE.splitlines()
    last_user = max(index for index, line in enumerate(lines) if line == "USER app")
    last_copy = max(index for index, line in enumerate(lines) if line.startswith("COPY "))
    check = next(
        index for index, line in enumerate(lines) if line.startswith('RUN test -z "$(find')
    )
    assert last_copy < last_user < check, "after every copy, and as the user the image runs as"
    command = " ".join(lines[check : check + 2])
    for path in ("/opt/lattice", "/opt/setup", "/brand", "/usr/local/bin/setup"):
        assert path in command
    assert "! -readable" in command
    assert "-type d ! -executable" in command


def test_the_smoke_test_makes_no_tenant_for_an_id_no_one_has() -> None:
    """`admin tenant` refuses an owner id that Supabase Auth doesn't know: a typo made a tenant
    that no one could open. The smoke test gives its other tenant a real account."""
    smoke = (ROOT / "packages/stackr/scripts/smoke").read_text()
    assert "someone-else" not in smoke
    assert "-other@stackr.local" in smoke


def _copies_with_a_symbolic_mode() -> list[tuple[Path, str, list[str]]]:
    """Each `COPY --chmod=…X` of every stackr image: its Dockerfile, its line, its sources."""
    found: list[tuple[Path, str, list[str]]] = []
    for dockerfile in sorted((ROOT / "packages/stackr/deploy").glob("*/Dockerfile")):
        for line in dockerfile.read_text().splitlines():
            if line.startswith("COPY ") and re.search(r"--chmod=\S*X", line):
                words = [word for word in line.split()[1:] if not word.startswith("--")]
                found.append((dockerfile, line, words[:-1]))
    return found


def test_a_folder_is_never_copied_with_a_symbolic_mode_for_the_builder_to_read() -> None:
    """BuildKit v0.20.2 drops the capital X of `a=rX`, so a folder copied with it can't be entered
    by the user the image runs as. A file has no x to lose, so a file may stay; a folder gets its
    modes from a `chmod` in a stage, as lattice's own image does."""
    copies = _copies_with_a_symbolic_mode()
    assert copies, "the files that remain: if none does, this test has nothing left to say"
    for dockerfile, line, sources in copies:
        for source in sources:
            assert not (ROOT / source).is_dir(), f"{dockerfile.parent.name}: {line}"


def test_grafanas_folders_get_their_modes_from_a_stage_and_are_read_by_the_build() -> None:
    lines = (ROOT / "packages/stackr/deploy/grafana/Dockerfile").read_text().splitlines()
    assert any(line.startswith("RUN chmod -R u=rwX,go=rX /files") for line in lines)
    assert any(line.startswith("COPY --from=files ") for line in lines)
    last_user = max(index for index, line in enumerate(lines) if line == "USER grafana")
    last_copy = max(index for index, line in enumerate(lines) if line.startswith("COPY "))
    check = next(
        index for index, line in enumerate(lines) if line.startswith('RUN test -z "$(find')
    )
    assert last_copy < check, "after every copy"
    assert last_user < check, "as the user it runs as"
    assert "-type d ! -perm -o=x" in lines[check], "BusyBox's find has no -readable"
    assert "-type f ! -perm -o=r" in lines[check]


def test_the_check_writes_the_mail_servers_lines_where_they_are_and_adds_the_rest(
    tmp_path: Path,
) -> None:
    check_published = load(SCRIPTS / "check-published")
    (tmp_path / ".env").write_text("A=1\nAUTH_SMTP_HOST=\nB=2\n")
    project = check_published.Project(tmp_path, "image")
    check_published.put_env(project, {"AUTH_SMTP_HOST": "mail", "AUTH_SMTP_PORT": "1025"})
    assert (tmp_path / ".env").read_text() == "A=1\nAUTH_SMTP_HOST=mail\nB=2\nAUTH_SMTP_PORT=1025\n"


def test_the_mail_servers_port_is_not_taken_for_a_published_one() -> None:
    """GoTrue dials `AUTH_SMTP_PORT`: the check's environment, which beats `.env`, sent it to a
    port no one listens on, and the first try of the invitation failed with 'connection refused'."""
    source = (SCRIPTS / "check-published").read_text()
    assert 'if name != "AUTH_SMTP_PORT"' in source
    compose = published.generate(ROOT / "packages/stackr").compose
    text = yaml.safe_dump(compose)
    assert "AUTH_SMTP_PORT:-587" in text, (
        "the variable the check must leave alone is the one in use"
    )
