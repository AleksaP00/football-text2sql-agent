"""Run the evaluation: make eval, or make eval ARGS="--only q07"."""

import argparse
import logging
from pathlib import Path

from text2sql.config import get_settings
from text2sql.db import Database
from text2sql.evaluation.cache import ResponseCache, ThrottledLLM
from text2sql.evaluation.questions import load_questions
from text2sql.evaluation.runner import QuestionOutcome, Runner, select_questions
from text2sql.llm.gemini import GeminiProvider
from text2sql.logging_setup import setup_logging
from text2sql.schema import load_system_prompt

EVAL_DIR = Path(__file__).parent
VERDICTS = {True: "OK", False: "WRONG", None: "JUDGE"}

logger = logging.getLogger("run_eval")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompt", default="v1", help="prompt version (default: v1)")
    parser.add_argument("--model", help="model name (default: LLM_MODEL from .env)")
    parser.add_argument(
        "--no-cache", action="store_true", help="ignore saved replies; new ones are still saved"
    )
    parser.add_argument(
        "--only", action="append", default=[], metavar="ID", help="e.g. q07; may be repeated"
    )
    return parser.parse_args()


def describe(outcome: QuestionOutcome) -> str:
    source = " (cached)" if outcome.cached else ""
    reason = f": {outcome.error or outcome.reason}" if outcome.error or outcome.reason else ""
    return f"{outcome.question.id} {VERDICTS[outcome.correct]:5}{source}{reason}"


def main() -> None:
    args = parse_args()
    setup_logging(json_logs=False)
    settings = get_settings()
    if args.model:
        settings = settings.model_copy(update={"llm_model": args.model})
    questions = select_questions(load_questions(EVAL_DIR / "questions.yaml"), args.only)

    db = Database(
        settings.agent_database_url.get_secret_value(),
        settings.max_rows,
        settings.statement_timeout,
    )
    try:
        llm = ThrottledLLM(GeminiProvider.from_settings(settings), settings.llm_rpm_limit)
        runner = Runner(
            llm,
            db,
            load_system_prompt(args.prompt),
            settings.llm_model or "",
            ResponseCache(EVAL_DIR / ".cache", read=not args.no_cache),
        )
        outcomes = []
        for number, question in enumerate(questions, start=1):
            logger.info("--- %s (%d/%d)", question.id, number, len(questions))
            outcomes.append(runner.evaluate(question))
            logger.info(describe(outcomes[-1]))
    finally:
        db.dispose()

    print("\n".join(describe(outcome) for outcome in outcomes))
    correct = sum(o.correct is True for o in outcomes)
    graded = sum(o.correct is not None for o in outcomes)
    print(f"\nCorrect: {correct}/{graded} graded, {len(outcomes) - graded} waiting for the judge")
    print(f"LLM calls: {llm.calls}")


if __name__ == "__main__":
    main()
