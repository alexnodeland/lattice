"""The fake server, installed as an operator installs a vetted one: a program in an environment.

`COMMAND` is what a `Connection` is given to start it, set once for the session by `conftest.py`.
"""

import sys
from pathlib import Path

FAKE_SERVER = Path(__file__).with_name("fake_server.py")

COMMAND: list[str] = []


def install(root: Path, *, version: str = "1.0.0", program: str = "fake") -> Path:
    """Lay out an environment that holds a release of the fake server, and return its program."""
    package = root / "lib" / "python3.12" / "site-packages" / f"fake-{version}.dist-info"
    package.mkdir(parents=True)
    (package / "METADATA").write_text(f"Metadata-Version: 2.1\nName: fake\nVersion: {version}\n")
    (package / "entry_points.txt").write_text("[console_scripts]\nfake = fake_server:main\n")
    started = root / "bin" / program
    started.parent.mkdir()
    run = f"import runpy\n\nrunpy.run_path({str(FAKE_SERVER)!r}, run_name='__main__')\n"
    started.write_text(f"#!{sys.executable} -I\n{run}")
    started.chmod(0o755)
    return started
