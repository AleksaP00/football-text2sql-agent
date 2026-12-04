import pytest

from text2sql.schema import VIEWS, load_system_prompt

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("view", VIEWS)
def test_prompt_describes_every_view_and_column(view: str) -> None:
    prompt = load_system_prompt("v1")
    section = prompt.split(f"### {view}:")[1].split("\n## ")[0].split("\n### ")[0]

    for column in VIEWS[view]:
        assert f"| {column} |" in section


def test_unknown_prompt_version_fails() -> None:
    with pytest.raises(FileNotFoundError):
        load_system_prompt("v999")
