import pytest

from recoverready.catalog import load_catalog


@pytest.fixture(scope="session")
def catalog():
    return load_catalog()
