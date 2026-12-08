.PHONY: up down up-gpu down-gpu logs migrate worker-parse worker-embed test lint format typecheck check

up:
	docker compose up --build -d

down:
	docker compose down

up-gpu:
	docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build -d

down-gpu:
	docker compose -f docker-compose.yml -f docker-compose.gpu.yml down

logs:
	docker compose logs -f

migrate:
	uv run alembic upgrade head

worker-parse:
	uv run python -m app.workers.parse_main

worker-embed:
	uv run python -m app.workers.embed_main

test:
	uv run pytest -v

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .

typecheck:
	uv run mypy app

check: lint typecheck test
