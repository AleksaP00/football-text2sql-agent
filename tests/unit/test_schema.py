import pytest

from text2sql.schema import PROMPTS_DIR, VIEWS, load_system_prompt

pytestmark = pytest.mark.unit

VERSIONS = sorted(path.stem.removeprefix("system_") for path in PROMPTS_DIR.glob("system_*.md"))


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("view", VIEWS)
def test_prompt_describes_every_view_and_column(view: str, version: str) -> None:
    prompt = load_system_prompt(version)
    section = prompt.split(f"### {view}:")[1].split("\n## ")[0].split("\n### ")[0]

    for column in VIEWS[view]:
        assert f"| {column} |" in section


def test_unknown_prompt_version_fails() -> None:
    with pytest.raises(FileNotFoundError):
        load_system_prompt("v999")
