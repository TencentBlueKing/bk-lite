#!/usr/bin/env bash
# 使用同一解释器对比网关契约，pytest 在隔离的 PostgreSQL 测试库运行。
set -euo pipefail
cd "$(dirname "$0")/.."
base=${1:?请指定目标分支的提交或分支名}
shift
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
python="$(cd "${UV_PROJECT_ENVIRONMENT:-.venv}" && pwd)/bin/python"
check="$PWD/scripts/check_openapi.py"
export DB_ENGINE=postgresql ENABLE_CELERY=true
export SECRET_KEY=openapi-local-test MINIO_ENDPOINT=127.0.0.1:9000 MINIO_USE_HTTPS=false
export MINIO_ACCESS_KEY=offline-test MINIO_SECRET_KEY=offline-test
git -C .. archive "$(git rev-parse --verify "$base^{commit}")" -- server/ | tar -xf - -C "$work"
(cd "$work/server" && "$python" "$check" --snapshot "$work/base.json" > /dev/null)
"$python" "$check" --base "$work/base.json" --changed "$work/changed.json" "$@"
"$python" -m pytest -q --tb=short \
    -p apps.core.openapi.tests.contract_plugin --openapi-changed="$work/changed.json" \
    apps/core/openapi/tests apps/*/tests/test_*openapi*.py \
    apps/workflow/tests/test_trigger_entrypoints.py apps/job_mgmt/tests/test_open_file_distribute_views.py \
    apps/cmdb/tests/test_falkordb_client.py apps/cmdb/tests/test_neo4j_client.py apps/cmdb/tests/test_export_graph_adapters.py \
    apps/monitor/tests/test_nats_policy_admin.py \
    apps/monitor/tests/test_metric_trend_summary.py apps/opspilot/tests/test_trend_report.py apps/opspilot/tests/test_pi_business_tools.py::TestCollectTools
