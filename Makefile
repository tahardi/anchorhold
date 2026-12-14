.DEFAULT_GOAL := pre-pr

.PHONY: pre-pr
pre-pr: format lint test vuln

.PHONY: sync
sync:
	uv sync --frozen

.PHONY: format
format:
	uv run --frozen ruff format --check .

.PHONY: format-fix
format-fix:
	uv run --frozen ruff format .
	uv run --frozen ruff check --fix .

.PHONY: lint
lint:
	uv run --frozen ruff check .

.PHONY: test
test:
	uv run --frozen pytest

.PHONY: vuln
vuln:
	uv export \
		--frozen \
		--no-hashes \
		--no-emit-project \
		--all-groups \
		-o audit-requirements.txt
	uv run --frozen pip-audit \
		--disable-pip \
		--no-deps \
		-r audit-requirements.txt
