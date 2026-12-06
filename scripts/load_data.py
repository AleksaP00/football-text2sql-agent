"""Load the Kaggle European Soccer Database (SQLite) into PostgreSQL.

Only the tables and columns the project needs are copied. The script is idempotent:
it drops and recreates the tables inside a single transaction.
"""

import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from psycopg import sql
from sqlalchemy import Connection, Date, Float, Integer, Text, create_engine, text
from sqlalchemy.types import TypeEngine

from text2sql.config import get_settings

ROOT = Path(__file__).resolve().parents[1]
SQLITE_PATH = ROOT / "data" / "raw" / "database.sqlite"
SQL_DIR = ROOT / "sql"
# Order matters: the role file grants access to views, so the views must exist first
SQL_FILES = ("01_views.sql", "02_readonly_role.sql")
AGENT_ROLE = "agent_ro"
EXPECTED_MATCHES = 25_979

logger = logging.getLogger("load_data")


@dataclass(frozen=True)
class TableSpec:
    """Which columns of a SQLite table to copy, and how to store them in Postgres."""

    source: str
    target: str
    columns: dict[str, type[TypeEngine]]
    primary_key: str
    indexes: tuple[str, ...] = ()


TABLES = (
    TableSpec("Country", "country", {"id": Integer, "name": Text}, "id"),
    TableSpec("League", "league", {"id": Integer, "country_id": Integer, "name": Text}, "id"),
    TableSpec(
        "Team",
        "team",
        {"team_api_id": Integer, "team_long_name": Text, "team_short_name": Text},
        "team_api_id",
    ),
    TableSpec(
        "Match",
        "match",
        {
            "id": Integer,
            "league_id": Integer,
            "season": Text,
            "stage": Integer,
            "date": Date,
            "home_team_api_id": Integer,
            "away_team_api_id": Integer,
            "home_team_goal": Integer,
            "away_team_goal": Integer,
        },
        "id",
        indexes=("season", "league_id", "home_team_api_id", "away_team_api_id"),
    ),
    TableSpec(
        "Player",
        "player",
        {
            "player_api_id": Integer,
            "player_name": Text,
            "birthday": Date,
            "height": Float,
            "weight": Integer,
        },
        "player_api_id",
    ),
    TableSpec(
        "Player_Attributes",
        "player_attributes",
        {
            "id": Integer,
            "player_api_id": Integer,
            "date": Date,
            "overall_rating": Integer,
            "potential": Integer,
            "preferred_foot": Text,
        },
        "id",
        indexes=("player_api_id",),
    ),
)


def prepare_frame(frame: pd.DataFrame, spec: TableSpec) -> pd.DataFrame:
    """Convert SQLite values to proper types (text dates, integers with missing values)."""
    result = frame.copy()
    for column, column_type in spec.columns.items():
        if column_type is Date:
            result[column] = pd.to_datetime(result[column]).dt.date
        elif column_type is Integer:
            # "Int64" keeps integers as integers even when some values are missing
            result[column] = result[column].astype("Int64")
    return result


def read_table(source: sqlite3.Connection, spec: TableSpec) -> pd.DataFrame:
    """Read the selected columns of one SQLite table."""
    columns = ", ".join(spec.columns)
    return pd.read_sql_query(f"SELECT {columns} FROM {spec.source}", source)


def write_table(target: Connection, frame: pd.DataFrame, spec: TableSpec) -> None:
    """Recreate one Postgres table with its data, primary key and indexes."""
    # CASCADE also drops views built on the table; they are recreated after loading
    target.execute(text(f"DROP TABLE IF EXISTS {spec.target} CASCADE"))
    frame.to_sql(spec.target, target, index=False, dtype=spec.columns, chunksize=5_000)
    target.execute(text(f"ALTER TABLE {spec.target} ADD PRIMARY KEY ({spec.primary_key})"))
    for column in spec.indexes:
        target.execute(text(f"CREATE INDEX ix_{spec.target}_{column} ON {spec.target} ({column})"))


def load_tables(source: sqlite3.Connection, target: Connection) -> None:
    """Copy every table and log how many rows were written."""
    for spec in TABLES:
        write_table(target, prepare_frame(read_table(source, spec), spec), spec)
        count = target.execute(text(f"SELECT count(*) FROM {spec.target}")).scalar_one()
        logger.info("Loaded %s: %d rows", spec.target, count)


def check_match_count(target: Connection) -> None:
    """Fail (and roll back) if the match table is incomplete."""
    count = target.execute(text("SELECT count(*) FROM match")).scalar_one()
    if count != EXPECTED_MATCHES:
        raise RuntimeError(f"Expected {EXPECTED_MATCHES} matches, got {count}")


def run_sql_file(target: Connection, path: Path) -> None:
    """Execute every statement in a SQL file."""
    # no_parameters sends the file as is, so several statements and "%" signs are allowed
    target.execution_options(no_parameters=True).exec_driver_sql(path.read_text(encoding="utf-8"))
    logger.info("Executed %s", path.name)


def set_agent_password(target: Connection, password: str) -> None:
    """Set the agent role password, so that it never has to be written in a SQL file."""
    query = text("SELECT 1 FROM pg_roles WHERE rolname = :name")
    if target.execute(query, {"name": AGENT_ROLE}).first() is None:
        raise RuntimeError(f"Role {AGENT_ROLE} does not exist: complete sql/02_readonly_role.sql")
    # ALTER ROLE does not accept bound parameters; psycopg quotes the value safely
    statement = sql.SQL("ALTER ROLE {} PASSWORD {}").format(
        sql.Identifier(AGENT_ROLE), sql.Literal(password)
    )
    # driver_connection is the real psycopg connection; SQLAlchemy's own cursor type
    # accepts only plain strings, and psycopg needs the composed statement object
    with target.connection.driver_connection.cursor() as cursor:  # pyright: ignore[reportOptionalMemberAccess]
        cursor.execute(statement)
    logger.info("Password set for %s", AGENT_ROLE)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not SQLITE_PATH.is_file():
        raise SystemExit(f"SQLite file not found: {SQLITE_PATH}")

    settings = get_settings()
    if settings.admin_database_url is None or settings.agent_db_password is None:
        raise SystemExit("Set ADMIN_DATABASE_URL and AGENT_DB_PASSWORD in .env to load data.")
    engine = create_engine(settings.admin_database_url.get_secret_value())
    read_only_uri = f"{SQLITE_PATH.as_uri()}?mode=ro"
    # engine.begin() is one transaction: either everything is loaded or nothing changes
    with closing(sqlite3.connect(read_only_uri, uri=True)) as source, engine.begin() as target:
        load_tables(source, target)
        check_match_count(target)
        for name in SQL_FILES:
            run_sql_file(target, SQL_DIR / name)
        set_agent_password(target, settings.agent_db_password.get_secret_value())
    engine.dispose()
    logger.info("Done")


if __name__ == "__main__":
    main()
