"""The prompt must not promise things the database does not have."""

import re
from collections.abc import Iterator

import pytest

from text2sql.config import get_settings
from text2sql.db import Database
from text2sql.schema import PROMPTS_DIR, VIEWS, load_system_prompt

pytestmark = pytest.mark.integration

VERSIONS = sorted(path.stem.removeprefix("system_") for path in PROMPTS_DIR.glob("system_*.md"))
EXAMPLES = {
    version: re.findall(r"```sql\n(.*?)```", load_system_prompt(version), re.DOTALL)
    for version in VERSIONS
}
EXAMPLE_QUERIES = sorted({query for queries in EXAMPLES.values() for query in queries})


@pytest.fixture(scope="module")
def db() -> Iterator[Database]:
    database = Database(get_settings().agent_database_url.get_secret_value())
    yield database
    database.dispose()


@pytest.mark.parametrize("view", VIEWS)
def test_view_columns_match(db: Database, view: str) -> None:
    result = db.execute_readonly(f"SELECT * FROM {view} LIMIT 0")

    assert result.error is None
    assert result.columns == VIEWS[view]


@pytest.mark.parametrize("version", VERSIONS)
def test_prompt_has_three_examples(version: str) -> None:
    assert len(EXAMPLES[version]) == 3


@pytest.mark.parametrize("query", EXAMPLE_QUERIES)
def test_prompt_examples_run_and_return_data(db: Database, query: str) -> None:
    result = db.execute_readonly(query)

    assert result.error is None
    assert result.rows
    assert result.rows[0][-1] is not None
