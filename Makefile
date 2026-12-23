.DEFAULT_GOAL := pre-pr

ifneq (,$(filter MINGW% MSYS% CYGWIN%,$(shell uname -s)))
ifndef USERPROFILE
export USERPROFILE := $(shell cygpath -w "$(HOME)")
endif
endif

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
		--ignore-vuln CVE-2026-137940 \
		-r audit-requirements.txt
