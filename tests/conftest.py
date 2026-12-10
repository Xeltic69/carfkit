import pytest

from carfkit.schema import load_schema


@pytest.fixture(scope="session")
def schema():
    """Compiled CARF v1.5 XSD (downloaded and SHA-256 verified on first use)."""
    return load_schema()
