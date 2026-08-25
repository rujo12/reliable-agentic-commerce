.PHONY: help install train test run demo verify docker up down clean

help:
	@echo "Reliable Agentic Commerce - make targets"
	@echo "  make install   - create venv + install deps"
	@echo "  make train     - generate synthetic data + train the model"
	@echo "  make test      - run the pytest suite (unit + integration + e2e)"
	@echo "  make run       - run the single-process app (http://localhost:8000)"
	@echo "  make verify    - run end-to-end verification against a running app"
	@echo "  make up        - docker compose up --build (Redpanda + Postgres profile)"
	@echo "  make down      - docker compose down -v"

install:
	python3 -m venv .venv && . .venv/bin/activate && pip install -U pip && pip install -r requirements.txt

train:
	. .venv/bin/activate && PYTHONPATH=. python ml/generate_training_data.py && PYTHONPATH=. python ml/train_model.py

test:
	. .venv/bin/activate && PYTHONPATH=. python -m pytest -q

run:
	. .venv/bin/activate && PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8000

verify:
	BASE_URL=$${BASE_URL:-http://localhost:8000} bash scripts/verify_demo.sh

up:
	docker compose up --build

down:
	docker compose down -v

clean:
	rm -f *.db *.db-* ml/data/*.csv server.log
