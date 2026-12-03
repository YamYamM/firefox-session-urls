.PHONY: venv test lint
venv:
	python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
test:
	.venv/bin/pytest
lint:
	.venv/bin/ruff check . && .venv/bin/mypy
