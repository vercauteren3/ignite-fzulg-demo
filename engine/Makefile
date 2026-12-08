.PHONY: install lint typecheck test check serve

install:
	pip install -e ".[dev]"

lint:
	ruff check .
	ruff format --check .

typecheck:
	mypy

test:
	pytest -q

check: lint typecheck test

serve:
	fzulg-draft serve
