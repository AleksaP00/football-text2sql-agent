.PHONY: up down load ask test test-integration lint fmt

up:
	docker compose up -d --wait

down:
	docker compose down

load:
	uv run python scripts/load_data.py

# make ask Q="How many matches are there?"
ask:
	uv run python scripts/ask.py "$(Q)"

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
