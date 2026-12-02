-- Semantic layer: readable views over the raw tables.
-- The agent can read only these views. Executed by scripts/load_data.py.

DROP VIEW IF EXISTS v_team_matches, v_matches, v_teams, v_leagues, v_player_ratings;

CREATE VIEW v_teams AS
SELECT
    team_api_id     AS team_id,
    team_long_name  AS team_name,
    team_short_name AS short_name
FROM team;

CREATE VIEW v_leagues AS
SELECT
    l.name AS league,
    c.name AS country
FROM league AS l
JOIN country AS c ON c.id = l.country_id;

-- One row per match
CREATE VIEW v_matches AS
SELECT
    m.id                  AS match_id,
    m.season,
    m.date                AS match_date,
    l.name                AS league,
    c.name                AS country,
    home.team_long_name   AS home_team,
    away.team_long_name   AS away_team,
    m.home_team_goal      AS home_goals,
    m.away_team_goal      AS away_goals,
    CASE
        WHEN m.home_team_goal > m.away_team_goal THEN 'H'
        WHEN m.home_team_goal < m.away_team_goal THEN 'A'
        ELSE 'D'
    END                   AS result
FROM match AS m
JOIN league AS l ON l.id = m.league_id
JOIN country AS c ON c.id = l.country_id
JOIN team AS home ON home.team_api_id = m.home_team_api_id
JOIN team AS away ON away.team_api_id = m.away_team_api_id;

-- Two rows per match, one from each team's point of view
CREATE VIEW v_team_matches AS
SELECT
    match_id,
    season,
    match_date,
    league,
    home_team  AS team,
    away_team  AS opponent,
    TRUE       AS is_home,
    home_goals AS goals_for,
    away_goals AS goals_against,
    CASE result WHEN 'H' THEN 3 WHEN 'D' THEN 1 ELSE 0 END AS points
FROM v_matches
UNION ALL
SELECT
    match_id,
    season,
    match_date,
    league,
    away_team  AS team,
    home_team  AS opponent,
    FALSE      AS is_home,
    away_goals AS goals_for,
    home_goals AS goals_against,
    CASE result WHEN 'A' THEN 3 WHEN 'D' THEN 1 ELSE 0 END AS points
FROM v_matches;

-- One row per player per rating date
CREATE VIEW v_player_ratings AS
SELECT
    p.player_api_id AS player_id, -- names repeat, so group players by id
    p.player_name,
    p.birthday,
    p.height,
    p.weight,
    a.date AS rating_date,
    a.overall_rating,
    a.potential,
    a.preferred_foot
FROM player_attributes AS a
JOIN player AS p ON p.player_api_id = a.player_api_id;
