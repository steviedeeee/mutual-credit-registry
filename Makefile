PYTHON ?= python
UV ?= uv
COMPOSE ?= docker compose

.DEFAULT_GOAL := help
.PHONY: help setup db db-stop schema migrate test test-unit test-integration \
        test-web test-all agreements lint fmt typecheck check clean \
        community superuser run

help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

setup: ## Create the virtualenv and install dependencies
	$(UV) sync --all-groups

db: ## Start Postgres (dev on :5432, test on :5433)
	$(COMPOSE) up -d db
	@echo "waiting for postgres..."
	@until $(COMPOSE) exec -T db pg_isready -U mlets >/dev/null 2>&1; do sleep 0.5; done
	@echo "postgres is up"

db-stop: ## Stop Postgres
	$(COMPOSE) down

migrate: ## Create Django's own tables (auth, admin, sessions)
	$(UV) run python manage.py migrate

schema: ## Create the domain tables from db/schema.sql
	$(UV) run python manage.py apply_domain_schema

test: ## Run the domain test suite (integration tests skip if Postgres is down)
	$(UV) run pytest

test-unit: ## Domain tests that need no database
	$(UV) run pytest tests/unit tests/property

test-integration: ## Domain tests against Postgres
	$(UV) run pytest tests/integration -v

test-web: ## The web tests (Django's own runner)
	$(UV) run python manage.py test mlets.web --noinput -v 2

test-all: test test-web ## Every test

agreements: ## Render the agreement and side-letters as PDFs
	$(UV) run python manage.py render_agreements --output docs/agreements

check: ## Django's system checks
	$(UV) run python manage.py check

lint: ## Lint
	$(UV) run ruff check .

fmt: ## Auto-fix lint findings
	$(UV) run ruff check --fix .

typecheck: ## Type check
	$(UV) run mypy src

community: ## Create the community (usage: make community SLUG=town NAME="My Town" UNIT="Credits")
	$(UV) run python manage.py create_community --slug $(SLUG) --name "$(NAME)" --unit "$(UNIT)"

superuser: ## Create an administrator login
	$(UV) run python manage.py createsuperuser

run: ## Run the development server on :8000
	$(UV) run python manage.py runserver 8000

clean: ## Remove caches
	rm -rf .pytest_cache .ruff_cache .hypothesis **/__pycache__
