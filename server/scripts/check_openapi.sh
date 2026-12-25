#!/usr/bin/env bash
# 在相同依赖、相同检查器下对比目标分支与当前工作区，不改工作区或数据库。
set -euo pipefail
cd "$(dirname "$0")/.."
base=${1:?请指定目标分支的提交或分支名}
shift
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
python="$PWD/.venv/bin/python"
check="$PWD/scripts/check_openapi.py"
export DB_ENGINE=sqlite DB_NAME=:memory: ENABLE_CELERY=true
export SECRET_KEY=openapi-local-test MINIO_ENDPOINT=127.0.0.1:9000 MINIO_USE_HTTPS=false
export MINIO_ACCESS_KEY=offline-test MINIO_SECRET_KEY=offline-test
git -C .. archive "$(git rev-parse --verify "$base^{commit}")" -- server/ | tar -xf - -C "$work"
(cd "$work/server" && "$python" "$check" --snapshot "$work/base.json" > /dev/null)
"$python" "$check" --base "$work/base.json" --changed "$work/changed.json" "$@"
"$python" -m pytest -o addopts='' -o log_cli=false --nomigrations --import-mode=importlib -q --tb=short \
    -p apps.core.openapi.tests.contract_plugin --openapi-changed="$work/changed.json" \
    apps/core/openapi/tests apps/*/tests/test_*openapi*.py \
    apps/workflow/tests/test_trigger_entrypoints.py apps/job_mgmt/tests/test_open_file_distribute_views.py \
    apps/cmdb/tests/test_falkordb_client.py apps/cmdb/tests/test_neo4j_client.py apps/cmdb/tests/test_export_graph_adapters.py \
    apps/monitor/tests/test_nats_policy_admin.py \
    apps/monitor/tests/test_metric_trend_summary.py apps/opspilot/tests/test_trend_report.py apps/opspilot/tests/test_pi_business_tools.py::TestCollectTools
