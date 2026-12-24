import pytest

from tests.connect.installed import COMMAND, install


@pytest.fixture(scope="session", autouse=True)
def fake_installed(tmp_path_factory: pytest.TempPathFactory) -> None:
    COMMAND[:] = [str(install(tmp_path_factory.mktemp("fake")))]
