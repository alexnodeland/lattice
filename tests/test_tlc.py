"""scripts/tlc: the jar it runs is the pinned one, however many runs download it at once.

scripts/tlc-fails: it passes only when TLC finds the named property violated.
"""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
JAR = b"the pinned jar's bytes"

CURL = """#!/usr/bin/env bash
# Writes $FAKE_DOWNLOAD to --output, slowly, so two runs' downloads overlap.
while [[ $# -gt 0 ]]; do [[ $1 == --output ]] && out=$2; shift; done
printf '%s' "${FAKE_DOWNLOAD:0:5}" >"$out"
sleep 0.3
printf '%s' "$FAKE_DOWNLOAD" >"$out"
"""
JAVA = """#!/usr/bin/env bash
# Checks that the jar on the classpath is whole, as TLC would read it, while the other run renames.
while [[ $# -gt 0 ]]; do [[ $1 == -cp ]] && jar=$2; shift; done
sleep 0.3
[[ $(cat "$jar") == "$FAKE_JAR" ]] || { echo "java: $jar is not whole" >&2; exit 3; }
echo "java ran $(basename "$jar")"
"""


@pytest.fixture
def scripts(tmp_path: Path) -> Path:
    """scripts/tlc, pinned to ``JAR``, with a curl and a java of the test's own on the PATH."""
    folder = tmp_path / "scripts"
    folder.mkdir()
    shutil.copy(ROOT / "scripts" / "tlc", folder / "tlc")
    digest = hashlib.sha256(JAR).hexdigest()
    (folder / "tlc.sha256").write_text(f"{digest}  tla2tools-9.9.9.jar\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, body in (("curl", CURL), ("java", JAVA)):
        (tools / name).write_text(body)
        (tools / name).chmod(0o755)
    (tmp_path / "Spec.tla").write_text("")
    return folder


def tlc(scripts: Path, download: bytes, *configs: str) -> subprocess.Popen[str]:
    root = scripts.parent
    env = {
        **os.environ,
        "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
        "TLC_CACHE": str(root / "cache"),
        "FAKE_DOWNLOAD": download.decode(),
        "FAKE_JAR": JAR.decode(),
    }
    return subprocess.Popen(
        [str(scripts / "tlc"), str(root / "Spec.tla"), *configs],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_the_pinned_tla2tools_is_1_7_4() -> None:
    pin = (ROOT / "scripts" / "tlc.sha256").read_text().split()
    assert pin == [
        "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88",
        "tla2tools-1.7.4.jar",
    ]


def test_runs_at_once_on_a_cold_cache_each_run_the_whole_jar(scripts: Path) -> None:
    runs = [tlc(scripts, JAR, "One.cfg") for _ in range(3)]
    results = [(run.wait(timeout=30), *run.communicate()) for run in runs]
    assert [code for code, _, _ in results] == [0, 0, 0], results
    assert all("java ran tla2tools-9.9.9.jar" in out for _, out, _ in results)
    assert sorted(p.name for p in (scripts.parent / "cache").iterdir()) == ["tla2tools-9.9.9.jar"]


def test_a_download_with_other_bytes_never_runs_nor_stays(scripts: Path) -> None:
    run = tlc(scripts, b"something else", "One.cfg")
    code, out, err = run.wait(timeout=30), *run.communicate()
    assert code == 1
    assert "is not tla2tools-9.9.9.jar" in err
    assert "java ran" not in out
    assert list((scripts.parent / "cache").iterdir()) == []


def test_a_cached_jar_with_other_bytes_never_runs(scripts: Path) -> None:
    cache = scripts.parent / "cache"
    cache.mkdir()
    (cache / "tla2tools-9.9.9.jar").write_bytes(b"tampered")
    run = tlc(scripts, JAR, "One.cfg")
    code, out, err = run.wait(timeout=30), *run.communicate()
    assert code == 1
    assert "remove it to download it again" in err
    assert "java ran" not in out


def test_each_configuration_runs_in_turn(scripts: Path) -> None:
    run = tlc(scripts, JAR, "One.cfg", "Two.cfg")
    code, out, _ = run.wait(timeout=30), *run.communicate()
    assert code == 0
    assert out.count("java ran") == 2
    assert "tlc: Spec.tla with One.cfg" in out
    assert "tlc: Spec.tla with Two.cfg" in out


def test_no_configuration_is_refused(scripts: Path) -> None:
    run = tlc(scripts, JAR)
    code, _, err = run.wait(timeout=30), *run.communicate()
    assert code == 2
    assert "name at least one configuration" in err


VERDICT = """#!/usr/bin/env bash
# TLC's answer for a configuration, by its name: Holds.cfg holds, the others fail as they say.
while [[ $# -gt 0 ]]; do [[ $1 == -config ]] && config=$2; shift; done
case "$config" in
  Holds.cfg) echo "Model checking completed. No error has been found."; exit 0 ;;
  Invariant.cfg) echo "Error: Invariant I1_Once is violated."; exit 12 ;;
  Action.cfg) echo "Error: Action property I3_Never is violated."; exit 13 ;;
  Temporal.cfg) echo "Error: Temporal properties were violated."; exit 13 ;;
  Other.cfg) echo "Error: Invariant I2_Else is violated."; exit 12 ;;
  *) echo "Error: Parsing or semantic analysis failed."; exit 1 ;;
esac
"""


def fails(scripts: Path, *pairs: str) -> subprocess.CompletedProcess[str]:
    """scripts/tlc-fails over a TLC that answers as ``VERDICT`` says."""
    root = scripts.parent
    shutil.copy(ROOT / "scripts" / "tlc-fails", scripts / "tlc-fails")
    (root / "bin" / "java").write_text(VERDICT)
    env = {
        **os.environ,
        "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
        "TLC_CACHE": str(root / "cache"),
        "FAKE_DOWNLOAD": JAR.decode(),
    }
    return subprocess.run(
        [str(scripts / "tlc-fails"), str(root / "Spec.tla"), *pairs],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.mark.parametrize(
    "pair",
    [
        "Invariant.cfg=I1_Once",
        "Action.cfg=I3_Never",
        "Temporal.cfg=I5_Settles",
    ],
)
def test_a_property_that_is_violated_passes(scripts: Path, pair: str) -> None:
    run = fails(scripts, pair)
    assert run.returncode == 0
    assert "is violated, as it must be" in run.stdout


def test_a_configuration_that_holds_fails(scripts: Path) -> None:
    run = fails(scripts, "Holds.cfg=I1_Once")
    assert run.returncode == 1
    assert "TLC finds no violation, and I1_Once should be violated" in run.stderr


def test_another_property_violated_fails(scripts: Path) -> None:
    run = fails(scripts, "Other.cfg=I1_Once")
    assert run.returncode == 1
    assert "TLC failed, but not on I1_Once" in run.stderr
    assert "I2_Else is violated" in run.stderr


def test_a_configuration_that_does_not_run_fails(scripts: Path) -> None:
    run = fails(scripts, "Broken.cfg=I1_Once")
    assert run.returncode == 1
    assert "Parsing or semantic analysis failed" in run.stderr


def test_every_configuration_is_tried_though_one_fails(scripts: Path) -> None:
    run = fails(scripts, "Holds.cfg=I1_Once", "Invariant.cfg=I1_Once")
    assert run.returncode == 1
    assert "Invariant.cfg: I1_Once is violated, as it must be" in run.stdout


def test_a_pair_with_no_property_is_refused(scripts: Path) -> None:
    for pair in ("Invariant.cfg", "Invariant.cfg="):
        run = fails(scripts, pair)
        assert run.returncode == 2
        assert "is not CONFIG.cfg=PROPERTY" in run.stderr


def test_no_pair_is_refused(scripts: Path) -> None:
    run = fails(scripts)
    assert run.returncode == 2
    assert "name at least one CONFIG.cfg=PROPERTY" in run.stderr
