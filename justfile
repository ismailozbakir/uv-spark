set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]

default:
    @just --list

test:
    uv run pytest

lint:
    uv run ruff check .
    uv run ruff format --check .
    uv run python -W error::SyntaxWarning -m compileall -q -qq bootstrap.py worker_pool.py scripts tests

fmt:
    uv run ruff format .

check: lint test

bump version:
    uv run python scripts/bump.py {{version}}
