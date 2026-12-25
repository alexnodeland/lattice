"""The release workflow's plan (scripts/release_plan.py): what it builds and publishes, and what
it refuses."""

import json
import re
from pathlib import Path

import pypi
import pytest
import release_plan as rp
import yaml

SHA = "a" * 40
LATER = "b" * 40


def releases(*paths: str, sha: str = SHA, version: str = "0.1.0") -> dict[str, str]:
    """release-please's outputs for packages it released, as of one commit."""
    names = {p: p.removeprefix("packages/") for p in paths}
    out = {f"{p}--tag_name": f"{n}-v{version}" for p, n in names.items()}
    return out | {f"{p}--sha": sha for p in paths}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A repository in which every package says version 0.1.0, and release-please knows them."""
    for each in rp.WHEELS:
        folder = tmp_path / each
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "pyproject.toml").write_text(
            f'[project]\nname = "{each.rsplit("/", 1)[-1]}-ai"\nversion = "0.1.0"\n'
        )
    config = {
        "packages": {
            each: {"package-name": each.rsplit("/", 1)[-1]} for each in [*rp.WHEELS, rp.STACKR]
        }
    }
    (tmp_path / "release-please-config.json").write_text(json.dumps(config))
    return tmp_path


def push(*paths: str, sha: str = SHA, publishing: bool = False) -> rp.Run:
    return rp.Run(
        event="push",
        sha=sha,
        released=paths,
        releases=releases(*paths),
        publishing=publishing,
    )


def on_tag(tag: str, mode: str = "rehearse", *, publishing: bool = False) -> rp.Run:
    return rp.Run(
        event="workflow_dispatch",
        sha=SHA,
        ref_type="tag",
        ref_name=tag,
        tag=tag,
        mode=mode,
        publishing=publishing,
    )


def test_the_stages_follow_the_packages_own_requirements() -> None:
    assert rp.check_stages() == []
    assert set(rp.WHEELS) == {
        "packages/lattice-core",
        "packages/evalr",
        "packages/artifactr",
        "packages/reflexr",
        "packages/grantr",
        "packages/relayr",
        "packages/portalr",
        "packages/portr",
        "packages/codr",
    }, "every package that ships a wheel is in a stage, and stackr is not"


def test_a_stage_out_of_order_is_found(root: Path) -> None:
    (root / "packages/lattice-core/pyproject.toml").write_text(
        '[project]\nname = "lattice-core"\nversion = "0.1.0"\ndependencies = ["portalr-ai>=0.1"]\n'
    )
    assert rp.check_stages(root) == [
        "packages/lattice-core requires portalr-ai, which is not published before it"
    ]


def test_a_release_on_its_own_push_is_built_attested_and_ordered(root: Path) -> None:
    made = rp.plan(
        push("packages/portalr", "packages/lattice-core", "packages/stackr", publishing=True), root
    )
    assert made.packages == ["packages/lattice-core", "packages/portalr"]
    assert made.stackr
    assert (made.write, made.publish) == (True, False), "a release run never publishes to PyPI"
    assert made.ordered == ["packages/lattice-core", "packages/portalr"]
    assert set(made.releases) == {
        f"{path}--{field}"
        for path in ("packages/lattice-core", "packages/portalr", "packages/stackr")
        for field in ("tag_name", "sha")
    }, "only the keys the jobs read: release-please's notes stay out of the outputs"


def test_a_release_run_never_publishes_whatever_the_pypi_switch(root: Path) -> None:
    for switch in (False, True):
        made = rp.plan(push("packages/evalr", publishing=switch), root)
        assert (made.write, made.publish) == (True, False)


def test_a_release_run_lists_one_dispatch_that_publishes_in_dependency_order(root: Path) -> None:
    run = push("packages/portalr", "packages/evalr", "packages/lattice-core", "packages/stackr")
    made = rp.plan(run, root)
    assert rp.next_steps(made, run) == [
        "gh workflow run release.yml --ref lattice-core-v0.1.0 "
        '-f tag="lattice-core-v0.1.0 evalr-v0.1.0 portalr-v0.1.0" -f mode=publish'
    ], "one dispatch, one approval; stackr's images were pushed by the release run"
    tag = on_tag("evalr-v0.1.0")
    assert rp.next_steps(rp.plan(tag, root), tag) == []
    stackr = push("packages/stackr")
    assert rp.next_steps(rp.plan(stackr, root), stackr) == [], "no wheel, nothing to publish"


def on_tags(*tags: str, mode: str = "publish", at: str = SHA) -> rp.Run:
    """A dispatch on the first of several tags, the others at ``at``."""
    return rp.Run(
        event="workflow_dispatch",
        sha=SHA,
        ref_type="tag",
        ref_name=tags[0],
        tag=" ".join(tags),
        mode=mode,
        publishing=True,
        tagged=dict.fromkeys(tags[1:], at),
    )


def test_one_dispatch_publishes_every_tag_of_a_release_in_dependency_order(root: Path) -> None:
    made = rp.plan(on_tags("portalr-v0.1.0", "stackr-v0.1.0", "lattice-core-v0.1.0"), root)
    assert made.packages == ["packages/lattice-core", "packages/portalr"]
    assert made.ordered == ["packages/lattice-core", "packages/portalr"]
    assert made.stackr, "stackr's tag in the list builds and pushes its images"
    assert (made.write, made.publish) == (True, True)
    assert made.releases == {
        "packages/lattice-core--tag_name": "lattice-core-v0.1.0",
        "packages/lattice-core--sha": SHA,
        "packages/portalr--tag_name": "portalr-v0.1.0",
        "packages/portalr--sha": SHA,
        "packages/stackr--tag_name": "stackr-v0.1.0",
        "packages/stackr--sha": SHA,
    }


def test_a_tag_at_another_commit_than_the_first_is_refused(root: Path) -> None:
    with pytest.raises(
        rp.Refused, match=r"evalr-v0\.1\.0 is not at lattice-core-v0\.1\.0's commit"
    ):
        rp.plan(on_tags("lattice-core-v0.1.0", "evalr-v0.1.0", at=LATER), root)
    unknown = rp.Run(**{**on_tags("lattice-core-v0.1.0", "evalr-v0.1.0").__dict__, "tagged": {}})
    with pytest.raises(rp.Refused, match="not at"):
        rp.plan(unknown, root)


def test_two_tags_of_one_package_are_refused(root: Path) -> None:
    with pytest.raises(rp.Refused, match="one tag a package"):
        rp.plan(on_tags("evalr-v0.1.0", "evalr-v0.1.0"), root)


def test_a_tag_of_blanks_is_a_branch_rehearsal(root: Path) -> None:
    made = rp.plan(rp.Run(event="workflow_dispatch", sha=SHA, tag="  "), root)
    assert made.packages == list(rp.WHEELS)
    assert not made.write


def test_a_release_whose_tag_is_another_commit_is_refused_with_how_to_run_it_on_the_tag(
    root: Path,
) -> None:
    run = rp.Run(
        event="push",
        sha=LATER,
        released=["packages/evalr"],
        releases=releases("packages/evalr"),
    )
    with pytest.raises(rp.Refused) as refusal:
        rp.plan(run, root)
    text = str(refusal.value)
    assert "evalr-v0.1.0 at aaaaaaaaaaaa" in text
    assert "this run is at bbbbbbbbbbbb" in text
    assert (
        "gh workflow run release.yml --ref evalr-v0.1.0 -f tag=evalr-v0.1.0 -f mode=publish" in text
    )
    assert "attaches and attests the wheels" in text
    assert "only if the PYPI_PUBLISH variable is true" in text
    assert "none is built" in text
    assert "pushes them" not in text, "a wheel's recovery doesn't talk of images"


def test_stackrs_release_at_another_commit_says_how_its_images_are_pushed(root: Path) -> None:
    run = rp.Run(
        event="push",
        sha=LATER,
        released=["packages/stackr"],
        releases=releases("packages/stackr"),
    )
    with pytest.raises(rp.Refused) as refusal:
        rp.plan(run, root)
    text = str(refusal.value)
    assert "stackr-v0.1.0 at aaaaaaaaaaaa" in text
    assert "-f tag=stackr-v0.1.0 -f mode=publish" in text
    assert "builds the images again, pushes them and adds them to the release's notes" in text
    assert "never on PyPI" in text
    assert "PYPI_PUBLISH" not in text, "stackr has no wheel: the switch is not its concern"


@pytest.mark.parametrize("sha", ["", "abc", "A" * 40, "g" * 40])
def test_a_released_package_without_a_full_commit_is_refused(root: Path, sha: str) -> None:
    run = rp.Run(
        event="push",
        sha=SHA,
        released=["packages/evalr"],
        releases={"packages/evalr--tag_name": "evalr-v0.1.0", "packages/evalr--sha": sha},
    )
    with pytest.raises(rp.Refused, match="gave packages/evalr no commit"):
        rp.plan(run, root)


def test_a_released_package_with_no_sha_at_all_is_refused(root: Path) -> None:
    run = rp.Run(event="push", sha=SHA, released=["packages/evalr"], releases={})
    with pytest.raises(rp.Refused, match="no commit"):
        rp.plan(run, root)


@pytest.mark.parametrize("path", ["packages/evalr", "packages/stackr"])
def test_a_released_package_without_a_tag_is_refused_not_a_key_error(
    path: str, root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    given = {f"{path}--sha": SHA}
    run = rp.Run(event="push", sha=SHA, released=[path], releases=given)
    with pytest.raises(rp.Refused, match=f"gave {path} no tag"):
        rp.plan(run, root)
    monkeypatch.setenv("EVENT", "push")
    monkeypatch.setenv("SHA", SHA)
    monkeypatch.setenv("PATHS_RELEASED", json.dumps([path]))
    monkeypatch.setenv("RELEASES", json.dumps(given))
    assert rp.main() == 1
    assert "no tag" in capsys.readouterr().err


def test_a_tag_whose_version_is_not_the_pyprojects_is_refused(root: Path) -> None:
    run = rp.Run(
        event="push",
        sha=SHA,
        released=["packages/evalr"],
        releases=releases("packages/evalr", version="0.2.0"),
    )
    with pytest.raises(rp.Refused, match=r"evalr-v0\.2\.0 .* whose pyproject.toml says 0\.1\.0"):
        rp.plan(run, root)


def test_a_push_that_releases_nothing_builds_nothing(root: Path) -> None:
    made = rp.plan(push(), root)
    assert made.packages == []
    assert not made.stackr
    assert made.ordered == []


def test_a_rehearsal_on_a_branch_builds_every_wheel_and_writes_nothing(root: Path) -> None:
    made = rp.plan(rp.Run(event="workflow_dispatch", sha=SHA, publishing=True), root)
    assert made.packages == list(rp.WHEELS)
    assert (made.write, made.publish, made.stackr) == (False, False, False)
    assert made.releases["packages/portalr--tag_name"] == "rehearsal"
    assert made.releases["packages/portalr--sha"] == SHA


def test_only_a_release_is_published_by_hand(root: Path) -> None:
    run = rp.Run(event="workflow_dispatch", sha=SHA, mode="publish", publishing=True)
    with pytest.raises(rp.Refused, match="only a release is published"):
        rp.plan(run, root)


def test_a_rehearsal_on_a_tag_builds_that_release_and_writes_nothing(root: Path) -> None:
    made = rp.plan(on_tag("evalr-v0.1.0", publishing=True), root)
    assert made.packages == ["packages/evalr"]
    assert made.releases == {"packages/evalr--tag_name": "evalr-v0.1.0", "packages/evalr--sha": SHA}
    assert (made.write, made.publish) == (False, False)


def test_publishing_a_tag_attaches_and_attests_whatever_the_pypi_switch(root: Path) -> None:
    without = rp.plan(on_tag("evalr-v0.1.0", "publish"), root)
    assert (without.write, without.publish) == (True, False)
    with_switch = rp.plan(on_tag("evalr-v0.1.0", "publish", publishing=True), root)
    assert (with_switch.write, with_switch.publish) == (True, True)


def test_stackrs_tag_rehearses_its_images_without_pushing_and_publishes_them_on_request(
    root: Path,
) -> None:
    rehearsal = rp.plan(on_tag("stackr-v0.1.0", publishing=True), root)
    assert rehearsal.packages == []
    assert rehearsal.stackr
    assert (rehearsal.write, rehearsal.publish) == (False, False), "builds the archives only"
    assert rehearsal.releases == {
        "packages/stackr--tag_name": "stackr-v0.1.0",
        "packages/stackr--sha": SHA,
    }
    published = rp.plan(on_tag("stackr-v0.1.0", "publish"), root)
    assert published.stackr
    assert (published.write, published.publish) == (True, False), "images, and never PyPI"
    switched = rp.plan(on_tag("stackr-v0.1.0", "publish", publishing=True), root)
    assert (switched.write, switched.publish) == (True, False), "the switch is not stackr's"
    assert json.loads(rp.outputs(switched, root)["ordered"]) == []


def test_a_rehearsal_on_a_tags_ref_with_no_tag_named_is_a_branch_rehearsal(root: Path) -> None:
    run = rp.Run(
        event="workflow_dispatch",
        sha=SHA,
        ref_type="tag",
        ref_name="evalr-v0.1.0",
        tag="",
        publishing=True,
    )
    made = rp.plan(run, root)
    assert made.packages == list(rp.WHEELS)
    assert (made.write, made.publish, made.stackr) == (False, False, False)


@pytest.mark.parametrize(
    ("run", "message"),
    [
        (
            rp.Run(event="workflow_dispatch", sha=SHA, tag="evalr-v0.1.0"),
            "run the workflow on the tag",
        ),
        (
            rp.Run(
                event="workflow_dispatch",
                sha=SHA,
                ref_type="tag",
                ref_name="x-v1",
                tag="evalr-v0.1.0",
            ),
            "run the workflow on the tag",
        ),
        (
            rp.Run(
                event="workflow_dispatch",
                sha=SHA,
                ref_type="tag",
                ref_name="nope-v1",
                tag="nope-v1",
            ),
            "not the tag of a package",
        ),
        (rp.Run(event="workflow_dispatch", sha=SHA, mode="ship"), "mode is rehearse or publish"),
        (rp.Run(event="pull_request", sha=SHA), "doesn't run on pull_request"),
    ],
)
def test_a_run_that_must_not_go_on_is_refused(root: Path, run: rp.Run, message: str) -> None:
    with pytest.raises(rp.Refused, match=message):
        rp.plan(run, root)


def test_the_outputs_are_what_the_workflow_reads(root: Path) -> None:
    out = rp.outputs(
        rp.plan(
            push("packages/relayr", "packages/artifactr", "packages/reflexr", publishing=True), root
        ),
        root,
    )
    ordered = json.loads(out["ordered"])
    assert [each["path"] for each in ordered] == [
        "packages/artifactr",
        "packages/reflexr",
        "packages/relayr",
    ]
    assert {each["slug"] for each in json.loads(out["packages"])} == {
        "artifactr",
        "reflexr",
        "relayr",
    }
    assert (out["publish"], out["write"], out["stackr"]) == ("false", "true", "false")


def test_the_environment_describes_the_run() -> None:
    env = {
        "EVENT": "push",
        "SHA": SHA,
        "PATHS_RELEASED": json.dumps(["packages/evalr"]),
        "RELEASES": json.dumps(releases("packages/evalr")),
        "PYPI_PUBLISH": "true",
        "TAGGED": json.dumps({"evalr-v0.1.0": SHA}),
    }
    run = rp.environment(env)
    assert run.tagged == {"evalr-v0.1.0": SHA}
    assert run.event == "push"
    assert run.publishing
    assert run.released == ["packages/evalr"]
    assert (
        rp.environment({"EVENT": "workflow_dispatch", "SHA": SHA, "INPUT_MODE": ""}).mode
        == "rehearse"
    )


def test_main_writes_the_outputs_and_refuses_with_a_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(target))
    monkeypatch.setenv("EVENT", "workflow_dispatch")
    monkeypatch.setenv("SHA", SHA)
    assert rp.main() == 0
    assert "packages=" in target.read_text()
    assert "rehearsal" in capsys.readouterr().err
    monkeypatch.setenv("EVENT", "pull_request")
    monkeypatch.delenv("GITHUB_OUTPUT")
    assert rp.main() == 1
    assert "doesn't run on pull_request" in capsys.readouterr().err


WORKFLOW = yaml.safe_load(
    (Path(__file__).parent.parent / ".github/workflows/release.yml").read_text()
)
JOBS = WORKFLOW["jobs"]


def steps_of(job: str) -> list[str]:
    """What each step of a job runs or uses, in order."""
    return [str(step.get("run") or step.get("uses")) for step in JOBS[job]["steps"]]


def permissions_of(job: str, level: str) -> set[str]:
    """The permissions of a job at one level."""
    granted = JOBS[job].get("permissions") or {}
    return {name for name, given in granted.items() if given == level}


def test_only_the_jobs_that_write_have_write_permissions() -> None:
    writers = {name for name in JOBS if permissions_of(name, "write")}
    assert writers == {"attach", "publish-images", "release-notes", "pypi-publish"}, (
        "a rehearsal reaches the build and check jobs only"
    )


def test_only_the_jobs_that_attest_or_publish_may_ask_for_an_identity_token() -> None:
    assert {name for name in JOBS if "id-token" in permissions_of(name, "write")} == {
        "attach",
        "publish-images",
        "pypi-publish",
    }


@pytest.mark.parametrize(
    ("job", "gate"),
    [
        ("attach", "needs.plan.outputs.write == 'true'"),
        ("publish-images", "needs.plan.outputs.write == 'true'"),
        ("release-notes", "needs.plan.outputs.write == 'true'"),
        ("pypi-approve", "needs.plan.outputs.publish == 'true'"),
        ("pypi-publish", "needs.plan.outputs.publish == 'true'"),
    ],
)
def test_a_job_that_writes_runs_only_where_the_plan_says_so(job: str, gate: str) -> None:
    assert gate in str(JOBS[job]["if"])


def direct_needs(job: str) -> list[str]:
    """The jobs a job names in its ``needs``."""
    named = JOBS[job].get("needs") or []
    return [named] if isinstance(named, str) else named


def needs_of(job: str) -> set[str]:
    """Every job a job comes after, directly or not."""
    return set(direct_needs(job)).union(*(needs_of(need) for need in direct_needs(job)))


@pytest.mark.parametrize("job", sorted(name for name in JOBS if "release-please" in needs_of(name)))
def test_a_job_after_release_please_runs_on_a_dispatch_too(job: str) -> None:
    gate = str(JOBS[job].get("if", ""))
    assert gate.startswith("${{ !cancelled() && "), (
        "release-please is skipped on a dispatch; without a status function, so is this job"
    )
    succeeded = [need for need in direct_needs(job) if f"needs.{need}.result == 'success'" in gate]
    held = set(succeeded).union(*(needs_of(need) for need in succeeded))
    unheld = [need for need in direct_needs(job) if need not in held]
    assert all(f"needs.{need}.result" in gate for need in unheld), (
        "each need must succeed, come before one that must, or have its result checked"
    )


def test_pypi_publishes_one_package_at_a_time_and_stops_at_the_first_failure() -> None:
    job = JOBS["pypi-publish"]
    assert job["strategy"]["max-parallel"] == 1
    assert job["strategy"]["fail-fast"] is True
    assert job["environment"] == "pypi-${{ matrix.package.name }}", "one environment a package"
    assert "needs.plan.outputs.ordered" in job["strategy"]["matrix"]["package"]


def test_one_approval_comes_before_every_package_is_published() -> None:
    gate = JOBS["pypi-approve"]
    assert gate["environment"] == "pypi-approval", "one environment, whose reviewers approve"
    assert gate["permissions"] == {}, "the approval holds no permission and no identity token"
    assert "pypi-check" in direct_needs("pypi-approve"), "approved after what PyPI is given"
    assert "pypi-approve" in direct_needs("pypi-publish")
    assert "needs.pypi-approve.result == 'success'" in JOBS["pypi-publish"]["if"]


def test_each_pypi_leg_verifies_then_requires_then_publishes_then_waits() -> None:
    steps = steps_of("pypi-publish")

    def at(fragment: str) -> int:
        found = [i for i, step in enumerate(steps) if fragment in step]
        assert len(found) == 1, f"{fragment} is in exactly one step"
        return found[0]

    order = [
        at("scripts/verify-attestation"),
        at("scripts/pypi.py require"),
        at("pypa/gh-action-pypi-publish"),
        at("scripts/pypi.py wait"),
    ]
    assert order == sorted(order), "verify, require what comes first, publish, then wait"


def test_what_each_package_requires_is_checked_before_the_approval() -> None:
    """An approval was once spent on a run whose first package could not be published."""
    [step] = [
        each for each in JOBS["pypi-check"]["steps"] if "pypi.py order" in each.get("run", "")
    ]
    assert "if" not in step, "a rehearsal runs it too, so its first run isn't a publish"
    assert "elif [[ $PUBLISH == true ]]; then\n  exit 1\n" in step["run"]
    assert step["env"]["PUBLISH"] == "${{ needs.plan.outputs.publish }}"
    assert "needs.pypi-check.result == 'success'" in JOBS["pypi-approve"]["if"]


def test_the_build_job_is_read_only() -> None:
    assert JOBS["build"]["permissions"] == {"contents": "read"}


def test_a_dispatch_has_a_concurrency_group_of_its_own() -> None:
    group = WORKFLOW["concurrency"]["group"]
    assert "github.event_name" in group
    assert "github.ref" in group


def test_a_release_run_does_not_publish_to_pypi() -> None:
    assert "needs.plan.outputs.publish == 'true'" in JOBS["pypi-publish"]["if"]


def test_a_package_requires_the_repositorys_packages_it_names_released_or_not() -> None:
    """A dispatch publishes one package: what it needs of the others must already be on PyPI, in
    the range the package gives, and not at the version the repository has."""
    portalr = rp.entry("packages/portalr")["requires"]
    assert [name.split(">=")[0] for name in portalr] == ["grantr", "lattice-core-ai"]
    declared = (rp.ROOT / "packages/portalr/pyproject.toml").read_text()
    for each in portalr:
        name, floor = each.split(">=")
        assert re.search(rf'"{name}(\[[\w,-]+\])?>={re.escape(floor)}"', declared), each
    assert rp.entry("packages/lattice-core")["requires"] == []
    assert rp.entry("packages/evalr")["requires"] == [], "its own extras name evalr: not itself"
    relayr = rp.entry("packages/relayr")["requires"]
    assert {name.split(">=")[0] for name in relayr} >= {"artifactr-ai", "reflexr", "evalr"}


@pytest.mark.parametrize("path", rp.WHEELS)
def test_every_range_the_packages_give_each_other_can_be_read(path: str) -> None:
    """So a release never finds at its approval that ``pypi.py`` can't tell what a range allows."""
    assert pypi.require(rp.entry(path)["requires"], lambda _: None) == rp.entry(path)["requires"]
    for each in rp.entry(path)["requires"]:
        pypi.in_range("1.0", re.sub(r"^[\w-]+", "", each))


def test_a_requirements_extras_and_marker_are_not_its_range(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[project]\n"
        "dependencies = [\"Lattice_Core-ai[sql, otel] >= 0.12.2 ; python_version > '3.12'\"]\n"
        '[project.optional-dependencies]\nall = ["evalr", "grantr>=1,<2"]\n'
    )
    assert rp.requirements(".", tmp_path) == {
        ("lattice-core-ai", ">=0.12.2"),
        ("evalr", ""),
        ("grantr", ">=1,<2"),
    }


def test_a_tag_dispatched_alone_still_carries_its_requirements() -> None:
    version = rp.project("packages/portalr")["version"]
    made = rp.plan(on_tag(f"portalr-v{version}", "publish", publishing=True), rp.ROOT)
    single = json.loads(rp.outputs(made)["ordered"])
    assert [each["path"] for each in single] == ["packages/portalr"]
    assert single[0]["requires"], "a one-package release has an ordering check all the same"
    assert (made.write, made.publish) == (True, True)


def test_main_lists_the_dispatches_in_a_release_runs_summary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    version = rp.project("packages/evalr")["version"]
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("EVENT", "push")
    monkeypatch.setenv("SHA", SHA)
    monkeypatch.setenv("PATHS_RELEASED", json.dumps(["packages/evalr"]))
    monkeypatch.setenv("RELEASES", json.dumps(releases("packages/evalr", version=str(version))))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert rp.main() == 0
    text = summary.read_text()
    assert "published nothing" in text
    assert f'gh workflow run release.yml --ref evalr-v{version} -f tag="evalr-v{version}"' in text
    assert "`pypi-approval`" in text


def test_every_plan_output_a_job_reads_is_declared_by_the_plan_job() -> None:
    declared = set(JOBS["plan"]["outputs"])
    text = (Path(__file__).parent.parent / ".github/workflows/release.yml").read_text()
    read = set(re.findall(r"needs\.plan\.outputs\.([a-z_]+)", text))
    assert read <= declared, f"read but not declared: {sorted(read - declared)}"
    assert declared == set(rp.outputs(rp.plan(rp.Run(event="workflow_dispatch", sha=SHA))))


def test_the_pypi_check_waits_for_an_attach_that_succeeded_wherever_the_run_writes() -> None:
    gate = JOBS["pypi-check"]["if"]
    assert "needs.attach.result == 'success'" in gate, "a cancelled attach must not pass"
    assert "needs.plan.outputs.write != 'true'" in gate, "a rehearsal has no attach to wait for"
