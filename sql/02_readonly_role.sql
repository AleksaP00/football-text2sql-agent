-- Read-only database role used by the agent. Executed by scripts/load_data.py after the views.
-- The password is NOT set here: load_data.py sets it from AGENT_DB_PASSWORD in .env.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'agent_ro'
    ) THEN
        CREATE ROLE agent_ro
        WITH LOGIN
        CONNECTION LIMIT 5;
    END IF;
END $$;

GRANT CONNECT ON DATABASE football TO agent_ro;

GRANT USAGE ON SCHEMA public TO agent_ro;

GRANT SELECT ON
    v_matches,
    v_team_matches,
    v_teams,
    v_leagues,
    v_player_ratings
TO agent_ro;

ALTER ROLE agent_ro
SET default_transaction_read_only = on;

ALTER ROLE agent_ro
SET statement_timeout = '5s';
