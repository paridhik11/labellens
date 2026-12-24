PYTHON ?= python3
VENV ?= .venv312
RUN_PYTHON ?= $(VENV)/bin/python

.PHONY: setup test test-all test-models lint verify-environment eval-sample api demo worker db-up

setup:
	"$(PYTHON)" -c 'import sys; assert sys.version_info[:2] == (3, 12), "Use Python 3.12: make setup PYTHON=/path/to/python3.12"'
	"$(PYTHON)" -m venv "$(VENV)"
	"$(RUN_PYTHON)" -m pip install -r requirements-demo.txt
	"$(RUN_PYTHON)" -m pip check

test:
	"$(RUN_PYTHON)" -m pytest -q -m "not slow"

test-all:
	"$(RUN_PYTHON)" -m pytest -q tests src/cv src/gen -m "not slow"

test-models:
	"$(RUN_PYTHON)" -m pytest -q tests -m slow

lint:
	"$(RUN_PYTHON)" -m ruff check src tests

verify-environment:
	"$(RUN_PYTHON)" scripts/verify_environment.py --require-isolation --require-tools

eval-sample:
	"$(RUN_PYTHON)" -m src.ir.eval --corpus data/processed/sample_regs.jsonl \
	  --queries data/eval/queries_sample.tsv --qrels data/eval/qrels_sample.tsv \
	  --out results/sample_results.md

api:
	"$(RUN_PYTHON)" -m uvicorn src.api.main:app --reload --host 127.0.0.1

demo:
	"$(RUN_PYTHON)" scripts/run_demo.py

# For LABELLENS_JOB_MODE=external. Uses the same .env database as the API.
worker:
	"$(RUN_PYTHON)" -m src.api.worker

db-up:
	docker compose up -d
