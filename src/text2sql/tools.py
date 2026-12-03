"""Tools the model is allowed to ask for."""

from text2sql.llm.base import ToolSpec

RUN_SQL = ToolSpec(
    name="run_sql",
    description=(
        "Run one read-only SQL query against the PostgreSQL football database and get "
        "the resulting rows. Only a single SELECT statement (WITH ... SELECT is fine) "
        "over the views described in the instructions is allowed. If the query fails, "
        "the error message is returned, so you can fix the query and call the tool again."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The PostgreSQL SELECT query to run."},
        },
        "required": ["query"],
    },
)
