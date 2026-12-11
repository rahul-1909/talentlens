PY ?= .venv/Scripts/python
.PHONY: install lint test eval dataset migrate api worker up
install:
	$(PY) -m pip install -e "backend[server,dev]"
lint:
	$(PY) -m ruff check backend eval
test:
	cd backend && ../$(PY) -m pytest
dataset:
	$(PY) eval/generate_dataset.py
eval:
	$(PY) eval/run_eval.py
migrate:
	cd backend && ../$(PY) -m alembic upgrade head
api:
	cd backend && ../$(PY) -m uvicorn talentlens.api.main:app --reload
worker:
	cd backend && ../$(PY) -m celery -A talentlens.workers.tasks worker --loglevel=INFO
up:
	docker compose -f infra/docker-compose.yml --env-file .env up --build
