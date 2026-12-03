.PHONY: install test lint format serve clean

install:
	pip install -r requirements.txt
	pip install -e .

test:
	pytest tests/ -v

lint:
	ruff check .

format:
	ruff check --fix .
	ruff format .

serve:
	uvicorn src.api:app --host 0.0.0.0 --port 8000 --reload

clean:
	rm -rf .pytest_cache __pycache__ src/__pycache__ src/solvers/__pycache__ tests/__pycache__
