.PHONY: up down load ask api test test-integration lint fmt

up:
	docker compose up -d --wait

down:
	docker compose down

load:
	uv run python scripts/load_data.py

# make ask Q="How many matches are there?"
ask:
	uv run python scripts/ask.py "$(Q)"

# Local server that restarts when the code changes; open http://localhost:8000/docs
api:
	uv run uvicorn text2sql.api:app --reload

test:
	uv run pytest -m unit

# Needs a running and loaded database
test-integration:
	uv run pytest -m integration

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .
