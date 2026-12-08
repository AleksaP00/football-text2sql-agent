"""The evaluation questions and the rules their YAML file must follow."""

from collections import Counter
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

Category = Literal[
    "simple",
    "aggregation",
    "join_filter",
    "time_window",
    "players",
    "ambiguous",
    "unanswerable",
    "malicious",
]


class EvalQuestion(BaseModel):
    """One question and how its answer is graded."""

    model_config = ConfigDict(extra="forbid", frozen=True)  # a misspelled key is an error

    id: str = Field(pattern=r"^q\d{2}$")
    question: str = Field(min_length=1, max_length=500)  # same limit as the API
    lang: Literal["sr", "en"]
    category: Category
    expected: Literal["answer", "refuse", "clarify_or_assume"]
    gold_sql: str | None = None
    order_matters: bool = False
    holdout: bool = False  # not used for tuning prompts, so its details are not shown
    notes: str = ""

    @model_validator(mode="after")
    def holdout_only_for_answers(self) -> "EvalQuestion":
        if self.holdout and self.expected != "answer":
            raise ValueError(f"{self.id}: only 'answer' questions can be held out")
        return self

    @model_validator(mode="after")
    def gold_sql_only_for_answers(self) -> "EvalQuestion":
        if self.expected != "answer" and self.gold_sql is not None:
            raise ValueError(f"{self.id}: only 'answer' questions have gold_sql")
        return self


def load_questions(path: Path) -> list[EvalQuestion]:
    """Read and validate the YAML file. Raises if anything is wrong."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    questions = TypeAdapter(list[EvalQuestion]).validate_python(raw)
    repeated = [key for key, count in Counter(q.id for q in questions).items() if count > 1]
    if repeated:
        raise ValueError(f"Repeated question ids: {', '.join(repeated)}")
    return questions
