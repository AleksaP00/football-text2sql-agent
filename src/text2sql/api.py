"""REST API: POST /api/v1/ask answers a question, GET /health reports if we can serve one."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from text2sql.agent import AgentResult, run_agent
from text2sql.config import get_settings
from text2sql.db import Database
from text2sql.llm.base import LLMError, LLMProvider
from text2sql.llm.gemini import GeminiProvider
from text2sql.logging_setup import setup_logging
from text2sql.schema import load_system_prompt

logger = logging.getLogger(__name__)

MAX_QUESTION_LENGTH = 500
DATABASE_DOWN = "The database is unavailable. Try again later."
LLM_DOWN = "The language model is unavailable. Try again later."


class AskRequest(BaseModel):
    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_LENGTH),
    ]


class AskResponse(BaseModel):
    answer: str
    sql: str | None
    columns: list[str]
    rows: list[list[Any]]  # straight from the database, not from the model
    steps: int
    input_tokens: int
    output_tokens: int
    latency_ms: int

    @classmethod
    def from_result(cls, result: AgentResult) -> "AskResponse":
        return cls(
            answer=result.answer,
            sql=result.sql,
            columns=list(result.columns),
            rows=[[_to_json_value(value) for value in row] for row in result.rows],
            steps=result.steps,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            latency_ms=result.latency_ms,
        )


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: str


def _to_json_value(value: Any) -> Any:
    # Postgres returns Decimal for AVG and ROUND, and JSON would turn it into a string
    return float(value) if isinstance(value, Decimal) else value


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create the shared objects once at startup and close them at shutdown."""
    setup_logging(json_logs=True)
    settings = get_settings()
    app.state.llm = GeminiProvider.from_settings(settings)
    app.state.system_prompt = load_system_prompt()
    app.state.db = Database(
        settings.agent_database_url.get_secret_value(),
        settings.max_rows,
        settings.statement_timeout,
    )
    try:
        yield
    finally:
        app.state.db.dispose()


# Endpoints ask for these through Depends, so tests can replace them with fakes
def get_llm(request: Request) -> LLMProvider:
    return request.app.state.llm


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_system_prompt(request: Request) -> str:
    return request.app.state.system_prompt


app = FastAPI(title="Football text-to-SQL agent", lifespan=lifespan)


# Plain "def", not "async def": the agent and the database block while they wait,
# so FastAPI must run these in a thread pool to keep serving other requests
@app.post(
    "/api/v1/ask",
    responses={code: {"model": ErrorResponse} for code in (422, 500, 502, 503)},
)
def ask(
    body: AskRequest,
    llm: Annotated[LLMProvider, Depends(get_llm)],
    db: Annotated[Database, Depends(get_db)],
    system_prompt: Annotated[str, Depends(get_system_prompt)],
) -> AskResponse:
    """Answer a question about European football, 2008/2009 to 2015/2016."""
    return AskResponse.from_result(run_agent(body.question, llm, db, system_prompt))


@app.get("/health", responses={503: {"model": ErrorResponse}})
def health(db: Annotated[Database, Depends(get_db)]) -> HealthResponse:
    """OK only if the database answers. The LLM is not called, to save quota."""
    result = db.execute_readonly("SELECT 1")
    if result.error is not None:
        logger.error("Health check failed: %s", result.error)
        raise HTTPException(status_code=503, detail=DATABASE_DOWN)
    return HealthResponse(status="ok")


def _error(status: int, code: str, message: str) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status)


# Every error leaves in the same shape. Details and traces go only to the log
@app.exception_handler(RequestValidationError)
def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    problems = [
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors()
    ]
    return _error(422, "invalid_request", "; ".join(problems))


@app.exception_handler(HTTPException)
def http_error(request: Request, error: HTTPException) -> JSONResponse:
    code = "database_unavailable" if error.status_code == 503 else "http_error"
    return _error(error.status_code, code, str(error.detail))


@app.exception_handler(LLMError)
def llm_unavailable(request: Request, error: LLMError) -> JSONResponse:
    logger.error("LLM request failed", exc_info=error)
    return _error(502, "llm_unavailable", LLM_DOWN)


@app.exception_handler(SQLAlchemyError)
def database_unavailable(request: Request, error: SQLAlchemyError) -> JSONResponse:
    # Mistakes in a query never get here; db.py returns those to the model
    logger.error("Database unavailable", exc_info=error)
    return _error(503, "database_unavailable", DATABASE_DOWN)


@app.exception_handler(Exception)
def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    logger.error("Unexpected error", exc_info=error)
    return _error(500, "internal_error", "Something went wrong on our side.")
