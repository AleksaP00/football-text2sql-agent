from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import load_data
from load_data import TABLES, prepare_frame
from text2sql.config import Settings

SPECS = {spec.target: spec for spec in TABLES}


def player_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "player_api_id": [1, 2],
            "player_name": ["A", "B"],
            "birthday": ["1992-02-29 00:00:00", "1987-06-24 00:00:00"],
            "height": [182.88, 170.18],
            "weight": [187.0, None],
        }
    )


@pytest.mark.unit
def test_text_dates_become_dates() -> None:
    result = prepare_frame(player_frame(), SPECS["player"])

    assert result["birthday"].tolist() == [date(1992, 2, 29), date(1987, 6, 24)]


@pytest.mark.unit
def test_integers_stay_integers_with_missing_values() -> None:
    result = prepare_frame(player_frame(), SPECS["player"])

    assert result["weight"].dtype == "Int64"
    assert result["weight"].isna().tolist() == [False, True]
    assert result["height"].tolist() == [182.88, 170.18]


@pytest.mark.unit
def test_match_table_has_no_xml_or_betting_columns() -> None:
    assert len(SPECS["match"].columns) == 9


@pytest.mark.unit
def test_loading_without_admin_settings_stops_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("ADMIN_DATABASE_URL", raising=False)
    monkeypatch.delenv("AGENT_DB_PASSWORD", raising=False)
    sqlite_file = tmp_path / "database.sqlite"
    sqlite_file.touch()
    monkeypatch.setattr(load_data, "SQLITE_PATH", sqlite_file)
    monkeypatch.setattr(
        load_data,
        "get_settings",
        lambda: Settings(agent_database_url="postgresql+psycopg://a:b@h/d", _env_file=None),
    )

    with pytest.raises(SystemExit, match="ADMIN_DATABASE_URL"):
        load_data.main()
