.PHONY: up down load test lint fmt

up:
	docker compose up -d --wait

down:
	docker compose down

load:
	uv run python scripts/load_data.py

test:
	uv run pytest -m unit

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .
