push:
	git add . && codegpt commit . && git push

clean:
	rm -Rf ./dist

install:
	uv sync --all-groups
	uv sync --all-extras

.PHONY: lint test
lint:
	@test -n "$(strip $(FILES))" || { echo "用法：make lint FILES='core/collection/enums.py ...'" >&2; exit 2; }
	uvx black@23.1.0 --check --config ../pyproject.toml -- $(FILES)
	uvx isort@5.10.1 --check-only --settings-path ../.isort.cfg -- $(FILES)
	uvx flake8@7.1.1 --config ../../server/.flake8 -- $(FILES)

test:
	@test -n "$(strip $(TEST))" || { echo "用法：make test TEST=tests/test_collection_runtime.py" >&2; exit 2; }
	uv run --frozen python -m pytest -q -- "$(TEST)"

run:
	uv run sanic server:app --host=0.0.0.0 --port=8083 --workers=1 --debug

build:
	docker build --target community -t bklite/stargazer -f ./support-files/docker/Dockerfile .

build-enterprise:
	@expected_enterprise_sha="$$(git -C ../.. ls-tree HEAD -- enterprise | awk '$$1 == "160000" && $$2 == "commit" {print $$3}')"; \
	actual_enterprise_sha="$$(git -C ../../enterprise rev-parse HEAD 2>/dev/null || true)"; \
	if [ -z "$$expected_enterprise_sha" ]; then \
		echo "ERROR: 主仓库 HEAD 未声明 enterprise gitlink" >&2; \
		exit 1; \
	fi; \
	if [ "$$actual_enterprise_sha" != "$$expected_enterprise_sha" ]; then \
		echo "ERROR: Enterprise 子模块版本不匹配 expected=$$expected_enterprise_sha actual=$${actual_enterprise_sha:-missing}" >&2; \
		echo "请执行: git submodule sync -- enterprise && git submodule update --init --checkout -- enterprise" >&2; \
		exit 1; \
	fi; \
	docker build \
		--build-context enterprise_src=../../enterprise/agents/stargazer/enterprise \
		--build-arg ENTERPRISE_SHA="$$expected_enterprise_sha" \
		--label "com.weops.stargazer.enterprise.revision=$$expected_enterprise_sha" \
		-t bklite/stargazer-enterprise \
		-f ./support-files/docker/Dockerfile \
		.
