"""The agent loop: the model asks for SQL, we check and run it, and the model answers."""

import logging
import time
from dataclasses import dataclass
from typing import Any

from text2sql.db import Database, QueryResult
from text2sql.llm.base import LLMProvider, Message, ToolCall
from text2sql.sql_guard import check_sql
from text2sql.tools import RUN_SQL

logger = logging.getLogger(__name__)

MAX_ROWS_FOR_MODEL = 50
NO_ANSWER = "I could not find an answer within the allowed number of steps."


@dataclass(frozen=True)
class SqlAttempt:
    """One query the model sent: what the guard decided and how the database reacted."""

    sql: str  # the rebuilt query if the guard accepted it, otherwise the model's text
    passed_guard: bool
    error: str | None = None


@dataclass(frozen=True)
class AgentResult:
    """The answer, the last successful query with its data, and what it cost."""

    answer: str
    sql: str | None
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]  # straight from the database, not from the model
    steps: int  # number of LLM calls
    input_tokens: int
    output_tokens: int
    latency_ms: int
    tool_calls: int = 0  # includes invalid and rejected calls
    attempts: tuple[SqlAttempt, ...] = ()

    @property
    def sql_errors(self) -> int:
        """Queries that reached the database and failed there."""
        return sum(a.passed_guard and a.error is not None for a in self.attempts)


def run_agent(
    question: str,
    llm: LLMProvider,
    db: Database,
    system_prompt: str,
    max_steps: int = 5,
) -> AgentResult:
    """Send the question to the LLM together with the run_sql tool.

    While the LLM asks for the tool: check the SQL with the guard,
    execute it, and send the result or the error back as a tool response.
    When the LLM returns text, return the answer. After max_steps LLM calls,
    return a message that no answer was found.
    """
    started = time.perf_counter()
    logger.info("Question: %s", question, extra={"question": question})
    messages = [
        Message(role="system", content=system_prompt),
        Message(role="user", content=question),
    ]
    answer = NO_ANSWER
    sql: str | None = None
    data = QueryResult()
    steps = input_tokens = output_tokens = tool_calls = 0
    attempts: list[SqlAttempt] = []

    while steps < max_steps:
        response = llm.generate(messages, [RUN_SQL])
        steps += 1
        input_tokens += response.input_tokens
        output_tokens += response.output_tokens
        messages.append(response.message)

        if not response.tool_calls:
            answer = response.text
            break

        # Every requested call needs its own reply, matched by the call id
        for call in response.tool_calls:
            attempt, result = _run_tool(call, db, steps)
            tool_calls += 1
            if attempt is not None:
                attempts.append(attempt)
                if attempt.error is None:
                    sql, data = attempt.sql, result
            messages.append(
                Message(
                    role="tool",
                    content=format_result(result),
                    tool_call_id=call.id,
                    tool_name=call.name,
                )
            )
    else:
        logger.warning("No answer after %d steps", max_steps, extra={"steps": steps})

    latency_ms = round((time.perf_counter() - started) * 1000)
    logger.info(
        "Finished: steps=%d input_tokens=%d output_tokens=%d latency_ms=%d",
        steps,
        input_tokens,
        output_tokens,
        latency_ms,
        extra={
            "steps": steps,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "latency_ms": latency_ms,
        },
    )
    return AgentResult(
        answer,
        sql,
        data.columns,
        data.rows,
        steps,
        input_tokens,
        output_tokens,
        latency_ms,
        tool_calls,
        tuple(attempts),
    )


def format_result(result: QueryResult) -> str:
    """Turn a query result into the text the model reads."""
    if result.error is not None:
        return f"Error: {result.error}"
    shown = result.rows[:MAX_ROWS_FOR_MODEL]
    lines = [" | ".join(result.columns)]
    lines += [" | ".join(str(value) for value in row) for row in shown]
    total = f"more than {result.row_count}" if result.truncated else str(result.row_count)
    lines.append(f"Total rows: {total}. Rows shown: {len(shown)}.")
    return "\n".join(lines)


def _run_tool(call: ToolCall, db: Database, step: int) -> tuple[SqlAttempt | None, QueryResult]:
    """Run one requested call. Every problem comes back as an error the model can read.

    The attempt is None when the call carried no query at all.
    """
    query = call.arguments.get("query")
    if call.name != RUN_SQL.name or not isinstance(query, str):
        logger.warning(
            "Invalid tool call: %s %s",
            call.name,
            call.arguments,
            extra={"step": step, "tool": call.name},
        )
        return None, QueryResult(error=f"Call {RUN_SQL.name} with a string argument 'query'.")

    logger.info("SQL: %s", query, extra={"step": step, "sql": query})
    guard = check_sql(query, db.max_rows)
    if not guard.ok:
        logger.warning(
            "Guard rejected the query: %s",
            guard.reason,
            extra={"step": step, "guard": "rejected", "reason": guard.reason},
        )
        rejected = QueryResult(error=f"Query rejected: {guard.reason}")
        return SqlAttempt(query, passed_guard=False, error=rejected.error), rejected
    logger.info("Guard accepted the query", extra={"step": step, "guard": "accepted"})

    result = db.execute_readonly(guard.sql)
    if result.error is None:
        logger.info(
            "Query returned %d rows",
            result.row_count,
            extra={"step": step, "row_count": result.row_count},
        )
    else:
        logger.warning(
            "Query failed: %s", result.error, extra={"step": step, "error": result.error}
        )
    return SqlAttempt(guard.sql, passed_guard=True, error=result.error), result
