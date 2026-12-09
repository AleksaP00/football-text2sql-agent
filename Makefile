.PHONY: up down logs load ask api ui eval test cov test-integration lint fmt

# Builds and starts everything. Only the database is waited for: before the first
# "make load" the api cannot be healthy yet (the agent_ro role does not exist)
up:
	docker compose up -d --build
	docker compose up -d --wait db

# Follow the logs of all services; stop with Ctrl+C
logs:
	docker compose logs -f

down:
	docker compose down

load:
	uv run python scripts/load_data.py

# make ask Q="How many matches are there?"
ask:
	uv run python scripts/ask.py "$(Q)"

# make eval PROMPT=v1 MODEL=... ARGS="--only q07"
PROMPT ?= v2
eval:
	uv run python eval/run_eval.py --prompt $(PROMPT) $(if $(MODEL),--model $(MODEL)) $(ARGS)

# Local server that restarts when the code changes; open http://localhost:8000/docs
api:
	uv run uvicorn text2sql.api:app --reload

# Demo page on http://localhost:8501; needs the API running
ui:
	uv run streamlit run ui/app.py --browser.gatherUsageStats=false --server.showEmailPrompt=false --server.address=localhost

test:
	uv run pytest -m unit

# Unit tests plus a coverage table; fails below 80% (the same command runs in CI)
cov:
	uv run pytest -m unit --cov

# Needs a running and loaded database
test-integration:
	uv run pytest -m integration

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .
