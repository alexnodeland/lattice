"""scripts/craft: what it unpacks is the pinned release's, however many runs fetch it."""

import hashlib
import io
import os
import re
import shutil
import stat
import subprocess
import tarfile
import threading
import zipfile
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal

import pytest

ROOT = Path(__file__).parent.parent
PINS = ROOT / "scripts" / "crafts"

CURL = """#!/usr/bin/env bash
# Writes $FAKE_DOWNLOAD's file to --output, slowly, so two runs' downloads overlap, and the URL
# it was asked for beside it. A URL that starts with one of $FAKE_REFUSED is a 403, and one that
# starts with $FAKE_TAMPERED gives other bytes.
echo "${@: -1}" >"$FAKE_DOWNLOAD.url"
for site in ${FAKE_REFUSED:-}; do [[ ${@: -1} == "$site"* ]] && exit 22; done
[[ -n ${FAKE_TAMPERED:-} && ${@: -1} == "$FAKE_TAMPERED"* ]] && FAKE_DOWNLOAD=/etc/hosts
while [[ $# -gt 0 ]]; do [[ $1 == --output ]] && out=$2; shift; done
head -c 5 "$FAKE_DOWNLOAD" >"$out"
sleep 0.3
cat "$FAKE_DOWNLOAD" >"$out"
"""
UNAME = """#!/usr/bin/env bash
[[ $1 == -s ]] && echo "${FAKE_SYSTEM:-Darwin}" || echo "${FAKE_MACHINE:-arm64}"
"""


def archive(*names: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as made:
        for name in names:
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFREG | 0o755) << 16
            made.writestr(info, "#!/bin/sh\n")
    return buffer.getvalue()


def tarball(*names: str, mode: Literal["w:gz", "w:xz"] = "w:gz") -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as made:
        for name in names:
            info = tarfile.TarInfo(name)
            info.mode, info.size = 0o755, 10
            made.addfile(info, io.BytesIO(b"#!/bin/sh\n"))
    return buffer.getvalue()


LINUX = tarball(
    "toolcraft-9.9.9-linux-x86_64/bin/toolcraft-cli",
    "toolcraft-9.9.9-linux-x86_64/share/doc/toolcraft/LICENSE-MIT",
    "toolcraft-9.9.9-linux-x86_64/share/doc/toolcraft/NOTICE",
    "toolcraft-9.9.9-linux-x86_64/share/toolcraft/models/ATTRIBUTION.txt",
    "toolcraft-9.9.9-linux-x86_64/share/toolcraft/models/ocr.rten.LICENCE.txt",
    "toolcraft-9.9.9-linux-x86_64/share/toolcraft/models/ocr.rten",
)
EMPTY = tarball("toolcraft-9.9.9-linux-aarch64/README.md")
CLI = archive("toolcraft-cli-9.9.9-macos-universal/toolcraft-cli")
WEB = archive("toolcraft-web-9.9.9/index.html", "toolcraft-web-9.9.9/x_bg.wasm")
ALONE = tarball("toolcraft-cli-9.9.9-linux-x86_64/toolcraft-cli")


def pin(*assets: tuple[bytes, str]) -> str:
    return "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for data, name in assets)


PIN = pin(
    (EMPTY, "toolcraft-9.9.9-linux-aarch64.tar.gz"),
    (LINUX, "toolcraft-9.9.9-linux-x86_64.tar.gz"),
    (CLI, "toolcraft-cli-9.9.9-macos-universal.zip"),
    (WEB, "toolcraft-web-9.9.9.zip"),
)


@pytest.fixture
def scripts(tmp_path: Path) -> Path:
    """scripts/craft, pinning toolcraft to `PIN`, with a curl and a uname of its own."""
    folder = tmp_path / "scripts"
    (folder / "crafts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "craft", folder / "craft")
    (folder / "crafts" / "toolcraft.sha256").write_text(PIN)
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, body in (("curl", CURL), ("uname", UNAME)):
        (tools / name).write_text(body)
        (tools / name).chmod(0o755)
    return folder


def craft(
    scripts: Path,
    what: str,
    download: bytes,
    *,
    app: str = "toolcraft",
    machine: tuple[str, str] = ("Darwin", "arm64"),
) -> subprocess.Popen[str]:
    root = scripts.parent
    fetched = root / f"download-{hashlib.sha256(download).hexdigest()}"
    fetched.write_bytes(download)
    env = {
        **os.environ,
        "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
        "CRAFT_CACHE": str(root / "cache"),
        "FAKE_DOWNLOAD": str(fetched),
        "FAKE_SYSTEM": machine[0],
        "FAKE_MACHINE": machine[1],
    }
    return subprocess.Popen(
        [str(scripts / "craft"), app, what],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def finished(run: subprocess.Popen[str]) -> tuple[int, str, str]:
    code = run.wait(timeout=30)
    out, err = run.communicate()
    return code, out, err


ASSET = re.compile(
    r"(?P<app>[a-z]+)(?P<kind>-cli|-web)?-(?P<version>\d+\.\d+\.\d+)"
    r"(?P<target>-linux-x86_64\.tar\.gz|-linux-aarch64\.tar\.gz|-macos-universal\.zip|\.zip)"
)


STORYTOLDS = sorted(
    path for path in PINS.glob("*.sha256") if path.stem not in {"freecad", "blender"}
)


@pytest.mark.parametrize("path", STORYTOLDS, ids=lambda path: path.stem)
def test_each_storytold_pin_names_four_assets_of_one_release(path: Path) -> None:
    lines = [line.split("  ") for line in path.read_text().splitlines()]
    assert all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest, _ in lines), "SHA-256s"
    found = [match for _, name in lines if (match := ASSET.fullmatch(name))]
    assert len(found) == len(lines) == 4, "one asset for each of what scripts/craft asks for"
    assert {match["app"] for match in found} == {path.stem}
    assert len({match["version"] for match in found}) == 1, "one release"
    assert sorted(((match["kind"] or "-cli")[1:], match["target"]) for match in found) == [
        ("cli", "-linux-aarch64.tar.gz"),
        ("cli", "-linux-x86_64.tar.gz"),
        ("cli", "-macos-universal.zip"),
        ("web", ".zip"),
    ]


def test_freecads_pin_is_its_releases_two_linux_appimages() -> None:
    lines = (PINS / "freecad.sha256").read_text().splitlines()
    names = [line.split("  ")[1] for line in lines]
    assert all(re.fullmatch(r"[0-9a-f]{64}", line.split("  ")[0]) for line in lines)
    assert [re.sub(r"\d+\.\d+\.\d+", "V", name) for name in names] == [
        "FreeCAD_V-Linux-aarch64-py311.AppImage",
        "FreeCAD_V-Linux-x86_64-py311.AppImage",
    ]
    assert len({re.findall(r"\d+\.\d+\.\d+", name)[0] for name in names}) == 1, "one release"


APPIMAGE = b"""#!/bin/sh
# An AppImage that unpacks itself as FreeCAD's does, beside where it is run.
[ "$1" = --appimage-extract ] || exit 1
mkdir -p squashfs-root/usr/bin squashfs-root/usr/share/licenses/FreeCAD
printf '#!/bin/sh\n' >squashfs-root/usr/bin/freecadcmd
chmod +x squashfs-root/usr/bin/freecadcmd
touch squashfs-root/usr/share/licenses/FreeCAD/LICENSE
"""


@pytest.fixture
def freecad(scripts: Path) -> Path:
    """scripts/craft, pinning FreeCAD's AppImages to `APPIMAGE`."""
    (scripts / "crafts" / "freecad.sha256").write_text(
        pin(
            (APPIMAGE, "FreeCAD_9.9.9-Linux-aarch64-py311.AppImage"),
            (APPIMAGE, "FreeCAD_9.9.9-Linux-x86_64-py311.AppImage"),
        )
    )
    return scripts


@pytest.mark.parametrize("machine", ["x86_64", "aarch64"])
def test_freecads_cli_is_its_appimages_freecadcmd(freecad: Path, machine: str) -> None:
    run = craft(freecad, "cli", APPIMAGE, app="freecad", machine=("Linux", machine))
    code, out, err = finished(run)
    assert code == 0, err
    assert out.strip().endswith("squashfs-root/usr/bin/freecadcmd")
    assert os.access(out.strip(), os.X_OK)
    code, out, _ = finished(
        craft(freecad, "notices", APPIMAGE, app="freecad", machine=("Linux", machine))
    )
    assert out.strip().endswith("usr/share/licenses/FreeCAD/LICENSE")


@pytest.mark.parametrize(
    ("what", "machine"), [("cli", ("Darwin", "arm64")), ("web", ("Linux", "x86_64"))]
)
def test_freecad_has_no_macos_cli_and_no_browser_build(
    freecad: Path, what: str, machine: tuple[str, str]
) -> None:
    code, _, err = finished(craft(freecad, what, APPIMAGE, app="freecad", machine=machine))
    assert code == 2
    assert f"FreeCAD has no {what} for {machine[0]}" in err


def test_blenders_pin_is_its_releases_linux_x86_64_tarball() -> None:
    (line,) = (PINS / "blender.sha256").read_text().splitlines()
    digest, name = line.split("  ")
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert re.fullmatch(r"blender-\d+\.\d+\.\d+-linux-x64\.tar\.xz", name)


BLENDER = tarball(
    # A file of the same name deeper than the root comes first, and is never the CLI.
    "blender-9.9.9-linux-x64/9.9/scripts/deep/blender",
    "blender-9.9.9-linux-x64/blender",
    "blender-9.9.9-linux-x64/blender-launcher",
    "blender-9.9.9-linux-x64/copyright.txt",
    "blender-9.9.9-linux-x64/license/license.md",
    "blender-9.9.9-linux-x64/9.9/datafiles/assets/LICENSE",
    mode="w:xz",
)


@pytest.fixture
def blender(scripts: Path) -> Path:
    """scripts/craft, pinning Blender's tarball to `BLENDER`."""
    (scripts / "crafts" / "blender.sha256").write_text(
        pin((BLENDER, "blender-9.9.9-linux-x64.tar.xz"))
    )
    return scripts


def test_blenders_cli_is_its_tarballs_blender_from_its_own_site(blender: Path) -> None:
    code, out, err = finished(
        craft(blender, "cli", BLENDER, app="blender", machine=("Linux", "x86_64"))
    )
    assert code == 0, err
    assert out.strip().endswith("blender-9.9.9-linux-x64/blender")
    url = (blender.parent / f"download-{hashlib.sha256(BLENDER).hexdigest()}.url").read_text()
    assert url.strip() == (
        "https://download.blender.org/release/Blender9.9/blender-9.9.9-linux-x64.tar.xz"
    )
    code, out, _ = finished(
        craft(blender, "notices", BLENDER, app="blender", machine=("Linux", "x86_64"))
    )
    assert [line.rsplit("/", 2)[-2:] for line in out.split()] == [
        ["blender-9.9.9-linux-x64", "copyright.txt"],
        ["license", "license.md"],
    ]


OWN, CLARKSON, DOTSRC = (
    "https://download.blender.org/",
    "https://mirror.clarkson.edu/blender/",
    "https://mirrors.dotsrc.org/blender/",
)


@pytest.mark.parametrize(
    ("refused", "tampered", "taken"),
    [((OWN,), "", CLARKSON), ((OWN, CLARKSON), "", DOTSRC), ((OWN,), CLARKSON, DOTSRC)],
)
def test_blender_comes_from_a_mirror_when_its_site_refuses_and_only_the_pinned_bytes(
    blender: Path,
    monkeypatch: pytest.MonkeyPatch,
    refused: tuple[str, ...],
    tampered: str,
    taken: str,
) -> None:
    monkeypatch.setenv("FAKE_REFUSED", " ".join(refused))
    monkeypatch.setenv("FAKE_TAMPERED", tampered)
    code, out, err = finished(
        craft(blender, "cli", BLENDER, app="blender", machine=("Linux", "x86_64"))
    )
    assert code == 0, err
    assert out.strip().endswith("blender-9.9.9-linux-x64/blender")
    url = (blender.parent / f"download-{hashlib.sha256(BLENDER).hexdigest()}.url").read_text()
    assert url.strip() == f"{taken}release/Blender9.9/blender-9.9.9-linux-x64.tar.xz"
    assert f"no blender-9.9.9-linux-x64.tar.xz from {OWN}" in err


REAL_CURL = """#!/usr/bin/env bash
# The real curl, sent to $QUIET for Blender's own site and to $SERVES for the first mirror, with
# scripts/craft's limits, but a second long and without its retries.
args=()
for arg in "$@"; do
  arg=${arg/#https:\\/\\/download.blender.org/$QUIET}
  args+=("${arg/#https:\\/\\/mirror.clarkson.edu\\/blender/$SERVES}")
done
for i in "${!args[@]}"; do
  case ${args[i]} in --speed-time) args[i + 1]=1 ;; --retry) args[i + 1]=0 ;; esac
done
exec "$CURL" "${args[@]}"
"""


class Quiet(BaseHTTPRequestHandler):
    """Answers with the first bytes of a download, and then nothing more until the test ends."""

    done = threading.Event()

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "1000000")
        self.end_headers()
        self.wfile.write(b"the first bytes")
        self.wfile.flush()
        self.done.wait(30)

    def log_message(self, format: str, *args: object) -> None: ...


class Serves(BaseHTTPRequestHandler):
    """Answers with Blender's tarball."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(len(BLENDER)))
        self.end_headers()
        self.wfile.write(BLENDER)

    def log_message(self, format: str, *args: object) -> None: ...


@contextmanager
def serving(handler: type[BaseHTTPRequestHandler]) -> Generator[str]:
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            Quiet.done.set()
            server.shutdown()
            thread.join()


def test_a_site_that_goes_quiet_is_given_up_on_for_the_next(
    blender: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    curl = shutil.which("curl")
    assert curl is not None
    monkeypatch.setenv("CURL", curl)
    (blender.parent / "bin" / "curl").write_text(REAL_CURL)
    with serving(Quiet) as quiet, serving(Serves) as serves:
        monkeypatch.setenv("QUIET", quiet)
        monkeypatch.setenv("SERVES", serves)
        code, out, err = finished(
            craft(blender, "cli", BLENDER, app="blender", machine=("Linux", "x86_64"))
        )
    assert code == 0, err
    assert out.strip().endswith("blender-9.9.9-linux-x64/blender")
    assert f"no blender-9.9.9-linux-x64.tar.xz from {OWN}" in err


def test_blender_from_nowhere_fails_and_leaves_no_asset(
    blender: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_REFUSED", " ".join((OWN, CLARKSON, DOTSRC)))
    code, out, err = finished(
        craft(blender, "cli", BLENDER, app="blender", machine=("Linux", "x86_64"))
    )
    assert (code, out) == (1, "")
    assert err.count("craft: no blender-9.9.9-linux-x64.tar.xz from ") == 3
    assert list((blender.parent / "cache").iterdir()) == []


@pytest.mark.parametrize(
    ("what", "machine"),
    [("cli", ("Linux", "aarch64")), ("cli", ("Darwin", "arm64")), ("web", ("Linux", "x86_64"))],
)
def test_blender_has_no_aarch64_or_macos_cli_and_no_browser_build(
    blender: Path, what: str, machine: tuple[str, str]
) -> None:
    code, _, err = finished(craft(blender, what, BLENDER, app="blender", machine=machine))
    assert code == 2
    assert f"Blender has no {what} for {machine[0]} {machine[1]}" in err


def test_runs_at_once_on_a_cold_cache_each_find_the_whole_cli(scripts: Path) -> None:
    runs = [craft(scripts, "cli", CLI) for _ in range(3)]
    results = [finished(run) for run in runs]
    assert [code for code, _, _ in results] == [0, 0, 0], results
    paths = {out.strip() for _, out, _ in results}
    assert len(paths) == 1
    (cli,) = paths
    assert cli.endswith("toolcraft-cli-9.9.9-macos-universal/toolcraft-cli")
    assert os.access(cli, os.X_OK)
    cache = scripts.parent / "cache"
    assert (cache / hashlib.sha256(CLI).hexdigest()).is_symlink()
    unpacked = [p for p in cache.iterdir() if p.name.startswith("unpacking.")]
    assert len(unpacked) == 1, "one run's unpacking is kept, and the others' go"


def test_on_linux_the_cli_is_the_tarballs(scripts: Path) -> None:
    code, out, _ = finished(craft(scripts, "cli", LINUX, machine=("Linux", "x86_64")))
    assert code == 0
    assert out.strip().endswith("toolcraft-9.9.9-linux-x86_64/bin/toolcraft-cli")


def test_a_cli_only_tarball_is_pinned_as_a_full_one_is(scripts: Path) -> None:
    alone = pin((ALONE, "toolcraft-cli-9.9.9-linux-x86_64.tar.gz"))
    (scripts / "crafts" / "toolcraft.sha256").write_text(alone)
    code, out, _ = finished(craft(scripts, "cli", ALONE, machine=("Linux", "x86_64")))
    assert code == 0
    assert out.strip().endswith("toolcraft-cli-9.9.9-linux-x86_64/toolcraft-cli")


def test_a_pin_of_both_tarballs_is_refused_before_anything_is_fetched(scripts: Path) -> None:
    both = PIN + pin((ALONE, "toolcraft-cli-9.9.9-linux-x86_64.tar.gz"))
    (scripts / "crafts" / "toolcraft.sha256").write_text(both)
    code, out, err = finished(craft(scripts, "cli", ALONE, machine=("Linux", "x86_64")))
    assert code == 1
    assert "must pin one asset like toolcraft(-cli)?-" in err
    assert out == ""
    assert not (scripts.parent / "cache").exists()


def test_the_notices_are_each_licence_and_notice_beside_the_cli(scripts: Path) -> None:
    code, out, _ = finished(craft(scripts, "notices", LINUX, machine=("Linux", "x86_64")))
    assert code == 0
    found = [line.split("toolcraft-9.9.9-linux-x86_64/")[1] for line in out.splitlines()]
    assert found == [
        "share/doc/toolcraft/LICENSE-MIT",
        "share/doc/toolcraft/NOTICE",
        "share/toolcraft/models/ATTRIBUTION.txt",
        "share/toolcraft/models/ocr.rten.LICENCE.txt",
    ]


def test_an_asset_without_what_was_asked_for_fails(scripts: Path) -> None:
    code, out, err = finished(craft(scripts, "cli", EMPTY, machine=("Linux", "aarch64")))
    assert code == 1
    assert "toolcraft-9.9.9-linux-aarch64.tar.gz holds no cli" in err
    assert out == ""


def test_the_browser_build_is_its_directory(scripts: Path) -> None:
    code, out, _ = finished(craft(scripts, "web", WEB))
    assert code == 0
    assert sorted(p.name for p in Path(out.strip()).iterdir()) == ["index.html", "x_bg.wasm"]


def test_a_download_with_other_bytes_is_never_unpacked_nor_kept(scripts: Path) -> None:
    code, out, err = finished(craft(scripts, "cli", archive("evil/toolcraft-cli")))
    assert code == 1
    assert "is not toolcraft-cli-9.9.9-macos-universal.zip" in err
    assert out == ""
    assert list((scripts.parent / "cache").iterdir()) == []


def test_a_cached_asset_with_other_bytes_is_never_unpacked(scripts: Path) -> None:
    cache = scripts.parent / "cache"
    cache.mkdir()
    (cache / "toolcraft-cli-9.9.9-macos-universal.zip").write_bytes(b"tampered")
    code, out, err = finished(craft(scripts, "cli", CLI))
    assert code == 1
    assert "remove it to download it again" in err
    assert out == ""


@pytest.mark.parametrize(
    ("app", "what", "message"),
    [
        ("toolcraft", "desktop", "no desktop for Darwin arm64"),
        ("othercraft", "cli", "no pin for othercraft"),
        ("../crafts/toolcraft", "cli", "no pin for ../crafts/toolcraft"),
    ],
)
def test_anything_else_is_refused(scripts: Path, app: str, what: str, message: str) -> None:
    code, _, err = finished(craft(scripts, what, CLI, app=app))
    assert code == 2
    assert message in err


def test_the_apps_brand_names_nothing_of_lattices() -> None:
    """The brand licence keeps its name to the official builds: RFC-0003 records the licence."""
    listed = subprocess.run(
        ["git", "grep", "-il", "artcraft", "--", "docs", "packages/*/src", "scripts"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert listed.stdout.split() == ["docs/rfcs/0003-native-files-as-artifacts.md"]
