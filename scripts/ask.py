"""Ask the agent one question from the terminal: make ask Q="How many matches are there?"."""

import argparse
import logging

from text2sql.agent import AgentResult, run_agent
from text2sql.config import get_settings
from text2sql.db import Database
from text2sql.llm.gemini import GeminiProvider
from text2sql.schema import load_system_prompt

MAX_PRINTED_ROWS = 20


def format_answer(result: AgentResult) -> str:
    """Everything worth seeing about one run, as plain text."""
    lines = ["", result.answer.strip(), ""]
    if result.sql is not None:
        lines += ["SQL:", result.sql.strip(), "", " | ".join(result.columns)]
        lines += [" | ".join(str(v) for v in row) for row in result.rows[:MAX_PRINTED_ROWS]]
        lines += [f"({len(result.rows)} rows)", ""]
    lines.append(
        f"steps={result.steps} input_tokens={result.input_tokens} "
        f"output_tokens={result.output_tokens} latency_ms={result.latency_ms}"
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    question = parser.parse_args().question.strip()
    if not question:
        parser.error('the question is empty, use: make ask Q="..."')

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)

    settings = get_settings()
    db = Database(
        settings.agent_database_url.get_secret_value(),
        settings.max_rows,
        settings.statement_timeout,
    )
    try:
        llm = GeminiProvider.from_settings(settings)
        print(format_answer(run_agent(question, llm, db, load_system_prompt())))
    finally:
        db.dispose()


if __name__ == "__main__":
    main()
