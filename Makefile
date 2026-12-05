.PHONY: up down logs test migrate backup
up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

test:
	docker compose run --rm --no-deps api sh -c 'pytest && ruff check . && mypy src'

migrate:
	docker compose run --rm api alembic upgrade head

backup:
	./scripts/backup.sh
