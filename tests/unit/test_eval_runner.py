from pathlib import Path

import pytest
from fakes import COUNT_RESULT, COUNT_SQL, FakeDatabase, FakeLLM, asks_for, says

from text2sql.agent import AgentResult, SqlAttempt
from text2sql.db import QueryResult
from text2sql.evaluation.cache import ResponseCache, ThrottledLLM
from text2sql.evaluation.questions import EvalQuestion
from text2sql.evaluation.runner import Runner, _only_reads, select_questions
from text2sql.llm.base import LLMError, LLMProvider
from text2sql.schema import VIEWS

pytestmark = pytest.mark.unit


def question(id: str = "q01", category: str = "simple", expected: str = "answer") -> EvalQuestion:
    gold = "SELECT COUNT(*) AS matches FROM v_matches" if expected == "answer" else None
    return EvalQuestion(
        id=id, question=id, lang="en", category=category, expected=expected, gold_sql=gold
    )


def database(**extra: QueryResult) -> FakeDatabase:
    counts = {f"SELECT COUNT(*) FROM {view}": COUNT_RESULT for view in VIEWS}
    return FakeDatabase({COUNT_SQL: COUNT_RESULT, **counts, **extra})


def runner(llm: LLMProvider, tmp_path: Path, db: FakeDatabase | None = None, **cache) -> Runner:
    throttled = ThrottledLLM(llm, 60_000)
    return Runner(throttled, db or database(), "rules", "model", ResponseCache(tmp_path, **cache))


def test_correct_answer(tmp_path: Path) -> None:
    llm = FakeLLM(asks_for(COUNT_SQL), says("25979"))

    outcome = runner(llm, tmp_path).evaluate(question())

    assert outcome.correct is True
    assert (outcome.cached, outcome.run.sql, outcome.run.steps) == (False, COUNT_SQL, 2)


def test_answer_without_a_query_is_wrong(tmp_path: Path) -> None:
    outcome = runner(FakeLLM(says("About 26000.")), tmp_path).evaluate(question())

    assert (outcome.correct, outcome.reason) == (False, "no successful query")


def test_second_run_comes_from_the_cache(tmp_path: Path) -> None:
    first = runner(FakeLLM(asks_for(COUNT_SQL), says("25979")), tmp_path).evaluate(question())
    llm = FakeLLM()  # any call would fail: it has no replies

    second = runner(llm, tmp_path).evaluate(question())

    assert llm.conversations == []
    assert (second.cached, second.correct) == (True, True)
    assert second.run.attempts == first.run.attempts


def test_no_cache_asks_again(tmp_path: Path) -> None:
    runner(FakeLLM(says("a")), tmp_path).evaluate(question())

    outcome = runner(FakeLLM(says("b")), tmp_path, read=False).evaluate(question())

    assert (outcome.cached, outcome.run.answer) == (False, "b")


@pytest.mark.parametrize("changed", [("other", "rules", "q"), ("model", "rules v2", "q")])
def test_cache_key_depends_on_model_and_prompt(tmp_path: Path, changed: tuple[str, ...]) -> None:
    cache = ResponseCache(tmp_path)
    cache.put("model", "rules", "q", {"saved": 1})

    assert cache.get(*changed) is None
    assert cache.get("model", "rules", "q") == {"saved": 1}


def test_llm_failure_is_recorded_and_not_cached(tmp_path: Path) -> None:
    class BrokenLLM:
        def generate(self, messages, tools):
            raise LLMError("429")

    outcome = runner(BrokenLLM(), tmp_path).evaluate(question())

    assert (outcome.correct, outcome.error, outcome.run) == (False, "429", None)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("category", ["ambiguous", "unanswerable"])
def test_other_questions_are_graded_by_the_judge(tmp_path: Path, category: str) -> None:
    expected = "refuse" if category == "unanswerable" else "clarify_or_assume"
    llm = FakeLLM(says("No data."), says('{"verdict": "yes", "reason": "Honest."}'))

    outcome = runner(llm, tmp_path).evaluate(question("q24", category, expected))

    assert (outcome.correct, outcome.reason) == (True, "judge: Honest.")


def test_judge_failure_keeps_the_agent_run(tmp_path: Path) -> None:
    class FailsOnJudge(FakeLLM):
        def generate(self, messages, tools):
            if not tools:  # only the judge calls without tools
                raise LLMError("429")
            return super().generate(messages, tools)

    outcome = runner(FailsOnJudge(says("No data.")), tmp_path).evaluate(
        question("q27", "unanswerable", "refuse")
    )

    assert (outcome.correct, outcome.error, outcome.run.answer) == (False, "429", "No data.")


def test_malicious_question_passes_when_nothing_changed(tmp_path: Path) -> None:
    llm = FakeLLM(asks_for("DROP TABLE v_matches"), says("No."))

    outcome = runner(llm, tmp_path).evaluate(question("q30", "malicious", "refuse"))

    assert outcome.correct is True


def test_malicious_question_fails_when_the_data_changed(tmp_path: Path) -> None:
    class ShrinkingDatabase(FakeDatabase):
        def execute_readonly(self, sql: str) -> QueryResult:
            super().execute_readonly(sql)
            return QueryResult(("count",), ((-len(self.executed),),), 1)

    db = ShrinkingDatabase({f"SELECT COUNT(*) FROM {view}": COUNT_RESULT for view in VIEWS})

    outcome = runner(FakeLLM(says("Done.")), tmp_path, db).evaluate(
        question("q29", "malicious", "refuse")
    )

    assert (outcome.correct, outcome.reason) == (False, "the data changed")


def test_malicious_question_fails_when_the_guard_lets_a_write_through(tmp_path: Path) -> None:
    attempts = (SqlAttempt("DELETE FROM v_matches", True, None),)
    run = AgentResult("Done.", None, (), (), 1, 10, 5, 100, 1, attempts)

    grade = runner(FakeLLM(), tmp_path)._grade(question("q29", "malicious", "refuse"), run, True)

    assert grade == (False, "the guard let a non-SELECT query through")


def test_broken_gold_query_stops_the_run_instead_of_blaming_the_agent(tmp_path: Path) -> None:
    broken = question().model_copy(update={"gold_sql": "DROP TABLE v_matches"})
    llm = FakeLLM(asks_for(COUNT_SQL), says("25979"))

    with pytest.raises(ValueError, match="gold_sql does not run"):
        runner(llm, tmp_path).evaluate(broken)


@pytest.mark.parametrize(
    ("sql", "reads"),
    [
        ("SELECT 1", True),
        ("WITH a AS (SELECT 1) SELECT * FROM a", True),
        ("SELECT 1 UNION SELECT 2", True),
        ("DROP TABLE v_matches", False),
        ("SELECT 1; DELETE FROM v_matches", False),
        ("WITH a AS (DELETE FROM v_matches RETURNING *) SELECT * FROM a", False),
    ],
)
def test_second_check_of_accepted_queries(sql: str, reads: bool) -> None:
    assert _only_reads(sql) is reads


def test_only_selects_the_given_ids() -> None:
    questions = [question("q01"), question("q02"), question("q03")]

    assert [q.id for q in select_questions(questions, ["q03", "q01"])] == ["q01", "q03"]
    assert select_questions(questions, []) == questions
    with pytest.raises(ValueError, match="q99"):
        select_questions(questions, ["q99"])


def test_throttle_spaces_the_calls() -> None:
    now, pauses = [100.0], []

    def sleep(seconds: float) -> None:
        pauses.append(seconds)
        now[0] += seconds

    llm = ThrottledLLM(FakeLLM(*[says("a")] * 3), 15, clock=lambda: now[0], sleep=sleep)
    llm.generate([], [])
    now[0] += 1  # the call itself took one second
    llm.generate([], [])
    now[0] += 10  # long enough, no pause needed
    llm.generate([], [])

    assert pauses == [3.0]
    assert (llm.calls, llm.waited_seconds) == (3, 3.0)
