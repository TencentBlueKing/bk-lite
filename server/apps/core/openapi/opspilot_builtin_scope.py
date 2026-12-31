"""OpsPilot 内置系统令牌的指定接口名单。令牌初始化和目录过滤共用这一份。"""

from apps.core.openapi.token_scope import MODE_ALLOWLIST, is_canonical_scope

OPSPILOT_BUILTIN_SYSTEM_ID = "opspilot-built-in"
OPSPILOT_BUILTIN_TOKEN_NAME = "opspilot-built-in"
CATALOG_ENDPOINT = "GET system-mgmt/openapi-catalog"
APM_TRACE_ENDPOINTS = ("GET apm/traces", "GET apm/traces/detail")

OPSPILOT_BUILTIN_ENDPOINTS = (
    "GET cmdb/models",
    "GET cmdb/model",
    "GET cmdb/model-attributes",
    "GET cmdb/model-associations",
    "GET cmdb/instances",
    "GET cmdb/instance",
    "POST cmdb/instance-create",
    "PUT cmdb/instance",
    "DELETE cmdb/instance",
    "POST cmdb/instance-batch-update",
    "POST cmdb/instance-batch-delete",
    "GET cmdb/instance-associations",
    "POST cmdb/instance-associations",
    "DELETE cmdb/instance-association",
    "GET log/groups",
    "GET log/search",
    *APM_TRACE_ENDPOINTS,
    "GET alerts/list",
    "GET alerts/detail",
    "GET alerts/events",
    "GET monitor/objects",
    "GET monitor/instances",
    "GET monitor/metrics",
    "GET monitor/metrics/instant",
    "GET monitor/metrics/range",
    CATALOG_ENDPOINT,
    "GET cmdb/fulltext-search",
    "GET cmdb/fulltext-search/stats",
    "GET cmdb/fulltext-search/by-model",
    "GET cmdb/topo/lite",
    "GET cmdb/topo/expand",
    "GET monitor/metrics/history",
    "GET monitor/hosts/snapshot",
    "GET monitor/hosts/top",
    "GET monitor/instances/metrics",
    "GET monitor/policy-alerts/active",
    "GET monitor/policy-alerts/segments",
    "POST job-mgmt/scripts",
    "POST job-mgmt/script",
    "POST job-mgmt/target-search",
    "POST job-mgmt/targets",
    "POST job-mgmt/playbooks",
    "POST job-mgmt/script-execute",
    "POST job-mgmt/script-execute-async",
    "POST job-mgmt/playbook-execute",
    "POST job-mgmt/file-distribute",
    "POST job-mgmt/job-status",
    "GET job-mgmt/job-detail",
    "POST job-mgmt/executions",
    "GET monitor/policy-admin/groups",
    "GET monitor/policy-admin/group",
    "GET monitor/policy-admin/standalone-policies",
    "GET monitor/policy-admin/standalone-policy",
    "GET monitor/policy-admin/instance-policy",
    "GET monitor/policy-admin/condition-metrics",
    "POST monitor/policy-admin/preview",
    "POST monitor/policy-admin/apply",
)


def opspilot_builtin_scope() -> dict:
    scope = {"mode": MODE_ALLOWLIST, "endpoints": list(OPSPILOT_BUILTIN_ENDPOINTS)}
    if not is_canonical_scope(scope):
        raise ValueError("opspilot builtin scope is not canonical")
    return scope
