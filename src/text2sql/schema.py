"""The database views the agent may use, and the system prompts that describe them.

Each prompt version holds its own description of the schema, so changing the wording
in a new version leaves the older ones exactly as they were evaluated.
"""

from pathlib import Path

PROMPTS_DIR = Path(__file__).parent / "prompts"

# Must match sql/01_views.sql (an integration test compares them with the database)
VIEWS: dict[str, tuple[str, ...]] = {
    "v_matches": (
        "match_id",
        "season",
        "match_date",
        "league",
        "country",
        "home_team",
        "away_team",
        "home_goals",
        "away_goals",
        "result",
    ),
    "v_team_matches": (
        "match_id",
        "season",
        "match_date",
        "league",
        "team",
        "opponent",
        "is_home",
        "goals_for",
        "goals_against",
        "points",
    ),
    "v_teams": ("team_id", "team_name", "short_name"),
    "v_leagues": ("league", "country"),
    "v_player_ratings": (
        "player_id",
        "player_name",
        "birthday",
        "height",
        "weight",
        "rating_date",
        "overall_rating",
        "potential",
        "preferred_foot",
    ),
}


def load_system_prompt(version: str = "v1") -> str:
    """Read prompts/system_<version>.md."""
    return (PROMPTS_DIR / f"system_{version}.md").read_text(encoding="utf-8")
