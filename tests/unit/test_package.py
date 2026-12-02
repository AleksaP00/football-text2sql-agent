import pytest

import text2sql


@pytest.mark.unit
def test_package_is_importable() -> None:
    assert text2sql.__doc__
