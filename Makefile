.DEFAULT_GOAL := pre-pr

.PHONY: pre-pr
pre-pr: test vuln

.PHONY: sync
sync:
	uv sync --frozen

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
