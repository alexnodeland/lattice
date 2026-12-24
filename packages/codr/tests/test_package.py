"""codr's package: its version is the distribution's."""

from importlib.metadata import version

import codr


def test_version_matches_the_distribution() -> None:
    assert codr.__version__ == version("codr-ai")
