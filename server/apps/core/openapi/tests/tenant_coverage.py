"""双租户测试覆盖登记表（安全红线 4 的机械化门禁）。

每个 @openapi_expose 暴露的端点必须在此登记其双租户 / 注入行为测试的
完整引用（"模块路径::测试函数名"）。test_governance.py 会校验：
1. 注册表中每个端点都有登记；
2. 每条登记的测试函数真实存在。

新暴露端点而未登记、或登记的测试被删除，pytest 即失败，合并被拒。
team_free 端点登记其「响应不含组织字段」断言测试。
"""

TENANT_ISOLATION_COVERAGE = {
    "POST workflow/trigger": [
        "apps.workflow.tests.test_trigger_entrypoints::test_openapi_trigger_uses_trusted_team_and_rejects_other_tenant",
    ],
    "POST workflow/webhook-test": [
        "apps.workflow.tests.test_trigger_entrypoints::test_webhook_test_session_captures_body_only_for_its_tenant",
    ],
    "POST workflow/workflows": [
        "apps.workflow.tests.test_openapi_workflow_execute::test_api_tenant_can_list_own_workflows",
        "apps.workflow.tests.test_openapi_workflow_execute::test_api_tenant_cannot_list_other_org_workflows",
        "apps.workflow.tests.test_openapi_workflow_execute::test_workflow_list_forged_team_is_rejected",
    ],
    "POST workflow/execute-async": [
        "apps.workflow.tests.test_openapi_workflow_execute::test_api_tenant_can_execute_own_workflow_async",
        "apps.workflow.tests.test_openapi_workflow_execute::test_api_tenant_cannot_execute_other_org_workflow",
        "apps.workflow.tests.test_openapi_workflow_execute::test_workflow_execute_async_forged_team_is_rejected",
    ],
    "GET patch-mgmt/module-data": [
        "apps.core.openapi.tests.test_gateway::test_tenant_can_read_own_org",
        "apps.core.openapi.tests.test_gateway::test_tenant_cannot_read_other_org",
        "apps.core.openapi.tests.test_gateway::test_forged_identity_headers_ignored",
    ],
    # cmdb 为锚点式注入：数据层隔离由函数自身现有权限逻辑承担（m1-notes.md），
    # 网关侧登记注入行为验证（锚点强制覆盖 / 透传 / 缺失拒绝）
    "GET cmdb/module-data": [
        "apps.core.openapi.tests.test_gateway::test_module_data_pages_follow_trusted_anchor",
        "apps.core.openapi.tests.test_gateway::test_api_token_anchor_forced_to_bound_team",
        "apps.core.openapi.tests.test_gateway::test_jwt_anchor_passthrough",
        "apps.core.openapi.tests.test_gateway::test_jwt_missing_anchor_rejected",
    ],
    "GET cmdb/instances": [
        "apps.cmdb.tests.test_openapi_instance_list::test_api_tenant_can_list_own_org_instances",
        "apps.cmdb.tests.test_openapi_instance_list::test_api_tenant_cannot_list_other_org_instances",
        "apps.cmdb.tests.test_openapi_instance_list::test_forged_team_is_rejected",
        "apps.core.openapi.tests.test_system_token_tenant::test_system_tenant_can_list_own_org_instances",
        "apps.core.openapi.tests.test_system_token_tenant::test_system_tenant_cannot_list_other_org_instances",
        "apps.core.openapi.tests.test_system_token_tenant::test_system_tenant_forged_acting_team_is_rejected",
    ],
    "GET cmdb/classifications": [
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_can_list_own_classifications",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_cannot_list_other_org_classifications",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_classifications_forged_team_is_rejected",
    ],
    "GET cmdb/models": [
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_can_list_own_models",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_cannot_list_other_org_models",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_models_forged_team_is_rejected",
    ],
    "GET cmdb/model": [
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_can_read_own_model",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_cannot_read_other_org_model",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_model_forged_team_is_rejected",
    ],
    "GET cmdb/model-attributes": [
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_can_read_own_model_attributes",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_cannot_read_other_org_model_attributes",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_model_attributes_forged_team_is_rejected",
    ],
    "GET cmdb/model-associations": [
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_can_read_own_model_associations",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_api_tenant_cannot_read_other_org_model_associations",
        "apps.cmdb.tests.test_openapi_cmdb_catalog::test_model_associations_forged_team_is_rejected",
    ],
    "POST cmdb/instance-create": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_create_instance_in_own_org",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_create_does_not_belong_to_other_org",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_instance_create_forged_team_is_rejected",
        "apps.core.openapi.tests.test_system_token_tenant::test_system_tenant_can_create_instance_in_own_org",
        "apps.core.openapi.tests.test_system_token_tenant::test_system_tenant_create_does_not_belong_to_other_org",
    ],
    "GET cmdb/instance": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_read_own_instance",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_cannot_read_other_org_instance",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_instance_forged_team_is_rejected",
    ],
    "PUT cmdb/instance": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_update_own_instance",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_cannot_update_other_org_instance",
    ],
    "DELETE cmdb/instance": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_delete_own_instance",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_cannot_delete_other_org_instance",
    ],
    "POST cmdb/instance-batch-create": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_batch_create_in_own_org",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_batch_create_does_not_belong_to_other_org",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_batch_create_forged_team_is_rejected",
    ],
    "POST cmdb/instance-batch-update": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_batch_update_own_instances",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_cannot_batch_update_other_org_instances",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_batch_update_forged_team_is_rejected",
    ],
    "POST cmdb/instance-batch-delete": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_batch_delete_own_instances",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_cannot_batch_delete_other_org_instances",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_batch_delete_forged_team_is_rejected",
    ],
    "GET cmdb/instance-associations": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_list_own_instance_associations",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_cannot_list_other_org_instance_associations",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_instance_associations_forged_team_is_rejected",
    ],
    "POST cmdb/instance-associations": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_create_association_in_own_org",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_cannot_create_association_to_other_org_instance",
    ],
    "DELETE cmdb/instance-association": [
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_can_delete_own_association",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_api_tenant_cannot_delete_other_org_association",
        "apps.cmdb.tests.test_openapi_cmdb_mutations::test_association_delete_forged_team_is_rejected",
    ],
    "POST job-mgmt/file-distribute": [
        "apps.job_mgmt.tests.test_open_file_distribute_views::test_api_tenant_can_distribute_own_file",
        "apps.job_mgmt.tests.test_open_file_distribute_views::test_api_tenant_cannot_distribute_other_tenant_file",
        "apps.job_mgmt.tests.test_open_file_distribute_views::test_forged_team_is_rejected_without_side_effects",
    ],
    "POST job-mgmt/targets-v2": [
        "apps.job_mgmt.tests.test_open_file_distribute_views::test_target_list_v2_tenant_reads_only_own_targets",
        "apps.job_mgmt.tests.test_open_file_distribute_views::test_target_list_v2_other_tenant_cannot_read_first_tenant_targets",
        "apps.job_mgmt.tests.test_open_file_distribute_views::test_target_list_v2_rejects_forged_team",
    ],
    "POST job-mgmt/scripts": [
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_can_list_own_scripts",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_cannot_list_other_org_scripts",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_script_list_forged_team_is_rejected",
    ],
    "POST job-mgmt/script-execute": [
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_can_execute_script_on_own_target",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_cannot_execute_script_on_other_tenant_target",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_script_execute_forged_team_is_rejected",
    ],
    "POST job-mgmt/script-execute-async": [
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_can_submit_async_script_on_own_target",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_cannot_submit_async_script_on_other_tenant_target",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_async_script_execute_forged_team_is_rejected",
    ],
    "POST job-mgmt/job-status": [
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_can_read_own_job_status",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_cannot_read_other_org_job_status",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_job_status_forged_team_is_rejected",
    ],
    "GET job-mgmt/job-detail": [
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_can_read_own_job_detail",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_api_tenant_cannot_read_other_org_job_detail",
        "apps.job_mgmt.tests.test_openapi_job_execute::test_job_detail_forged_team_is_rejected",
    ],
    "POST job-mgmt/script": [
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_can_describe_own_script_without_content",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_cannot_describe_other_org_script",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_script_describe_forged_team_is_rejected",
    ],
    "POST job-mgmt/target-search": [
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_can_search_own_targets",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_cannot_search_other_org_targets",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_target_search_forged_team_is_rejected",
    ],
    "POST job-mgmt/targets": [
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_can_list_own_targets",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_cannot_list_other_org_targets",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_target_list_forged_team_is_rejected",
    ],
    "POST job-mgmt/playbooks": [
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_can_list_own_playbooks_without_content",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_cannot_list_other_org_playbooks",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_playbook_list_forged_team_is_rejected",
    ],
    "POST job-mgmt/playbook-execute": [
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_can_execute_own_playbook",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_cannot_execute_other_org_playbook",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_playbook_execute_forged_team_is_rejected",
    ],
    "POST job-mgmt/executions": [
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_can_list_own_executions_without_output",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_api_tenant_cannot_list_other_org_executions",
        "apps.job_mgmt.tests.test_openapi_job_queries::test_execution_history_forged_team_is_rejected",
    ],
    "GET alerts/list": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_list_own_org_alerts",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_alerts",
        "apps.alerts.tests.test_openapi_gateway::test_list_forged_team_is_rejected",
    ],
    "GET alerts/detail": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_read_own_alert",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_read_other_org_alert",
        "apps.alerts.tests.test_openapi_gateway::test_detail_forged_team_is_rejected",
    ],
    "GET alerts/events": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_list_own_alert_events",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_alert_events",
        "apps.alerts.tests.test_openapi_gateway::test_events_forged_team_is_rejected",
    ],
    "POST alerts/assign": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_assign_own_alert",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_assign_other_org_alert",
        "apps.alerts.tests.test_openapi_gateway::test_assign_forged_team_is_rejected",
    ],
    "POST alerts/acknowledge": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_acknowledge_own_alert",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_acknowledge_other_org_alert",
        "apps.alerts.tests.test_openapi_gateway::test_acknowledge_forged_team_is_rejected",
    ],
    "POST alerts/reassign": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_reassign_own_alert",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_reassign_other_org_alert",
        "apps.alerts.tests.test_openapi_gateway::test_reassign_forged_team_is_rejected",
    ],
    "POST alerts/close": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_close_own_pending_alert_without_assignee",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_close_other_org_alert",
        "apps.alerts.tests.test_openapi_gateway::test_close_forged_team_is_rejected",
    ],
    "POST alerts/batch-action": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_batch_close_own_alerts",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_batch_close_other_org_alerts",
        "apps.alerts.tests.test_openapi_gateway::test_batch_action_forged_team_is_rejected",
    ],
    "POST alerts/shield-create": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_create_shield",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_create_shield_does_not_belong_to_other_org",
        "apps.alerts.tests.test_openapi_gateway::test_shield_create_forged_team_is_rejected",
    ],
    "POST alerts/shield-operate": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_operate_own_shield",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_operate_other_org_shield",
        "apps.alerts.tests.test_openapi_gateway::test_shield_operate_forged_team_is_rejected",
    ],
    "PUT alerts/shield": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_update_own_shield",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_update_other_org_shield",
        "apps.alerts.tests.test_openapi_gateway::test_shield_update_forged_team_is_rejected",
    ],
    "DELETE alerts/shield": [
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_can_delete_own_shield",
        "apps.alerts.tests.test_openapi_gateway::test_api_tenant_cannot_delete_other_org_shield",
        "apps.alerts.tests.test_openapi_gateway::test_shield_delete_forged_team_is_rejected",
    ],
    "GET monitor/objects": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_visible_objects",
        "apps.monitor.tests.test_openapi_gateway::test_other_tenant_sees_the_same_visible_objects",
        "apps.monitor.tests.test_openapi_gateway::test_objects_forged_team_is_rejected",
    ],
    "GET monitor/instances": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_own_instances",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_instances",
        "apps.monitor.tests.test_openapi_gateway::test_instances_forged_team_is_rejected",
    ],
    "GET monitor/policies": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_own_policies",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_policies",
        "apps.monitor.tests.test_openapi_gateway::test_policies_forged_team_is_rejected",
    ],
    "GET monitor/metrics": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_metrics_without_query",
        "apps.monitor.tests.test_openapi_gateway::test_hidden_object_metrics_are_rejected",
    ],
    "GET monitor/metrics/instant": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_query_own_metric_instant",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_query_other_org_metric",
        "apps.monitor.tests.test_openapi_gateway::test_metric_query_rejects_raw_query",
    ],
    "GET monitor/metrics/range": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_query_other_org_metric_range",
        "apps.monitor.tests.test_openapi_gateway::test_metric_range_rejects_window_over_six_hours",
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_metric_range_rejects_both_instance_forms",
    ],
    "GET monitor/metrics/history": [
        "apps.monitor.tests.test_openapi_metric_history::test_history_limits_series_to_authorized_instances",
        "apps.monitor.tests.test_openapi_metric_history::test_opspilot_history_uses_scoped_gateway_and_hides_points",
        "apps.monitor.tests.test_openapi_gateway::test_history_keeps_authorized_instances_per_tenant",
    ],
    "GET monitor/hosts/snapshot": [
        "apps.monitor.tests.test_openapi_gateway::test_gateway_host_summaries_ignore_foreign_series",
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_monitor_queries_keep_each_tenant_org",
    ],
    "GET monitor/hosts/top": [
        "apps.monitor.tests.test_openapi_gateway::test_gateway_host_summaries_ignore_foreign_series",
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_monitor_queries_keep_each_tenant_org",
    ],
    "GET monitor/instances/metrics": [
        "apps.monitor.tests.test_openapi_gateway::test_gateway_instance_metrics_paginate_before_filtering",
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_monitor_queries_keep_each_tenant_org",
    ],
    "GET monitor/policy-alerts/active": [
        "apps.monitor.tests.test_openapi_gateway::test_gateway_alerts_paginate_only_authorized_rows",
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_monitor_queries_keep_each_tenant_org",
    ],
    "GET monitor/policy-alerts/segments": [
        "apps.monitor.tests.test_openapi_gateway::test_gateway_alerts_paginate_only_authorized_rows",
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_monitor_queries_keep_each_tenant_org",
    ],
    "GET monitor/policy-admin/groups": [
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_can_list_own_policy_admin_groups",
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_cannot_list_other_org_policy_admin_groups",
        "apps.monitor.tests.test_openapi_policy_admin::test_policy_admin_groups_forged_team_is_rejected",
    ],
    "GET monitor/policy-admin/group": [
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_can_read_own_policy_admin_group",
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_cannot_read_other_org_policy_admin_group",
        "apps.monitor.tests.test_openapi_policy_admin::test_policy_admin_group_forged_team_is_rejected",
    ],
    "GET monitor/policy-admin/standalone-policies": [
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_can_list_own_standalone_policies",
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_cannot_list_other_org_standalone_policies",
        "apps.monitor.tests.test_openapi_policy_admin::test_standalone_policies_forged_team_is_rejected",
    ],
    "GET monitor/policy-admin/standalone-policy": [
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_can_read_own_standalone_policy",
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_cannot_read_other_org_standalone_policy",
        "apps.monitor.tests.test_openapi_policy_admin::test_standalone_policy_forged_team_is_rejected",
    ],
    "GET monitor/policy-admin/instance-policy": [
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_can_read_own_instance_policy",
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_cannot_read_other_org_instance_policy",
        "apps.monitor.tests.test_openapi_policy_admin::test_instance_policy_forged_team_is_rejected",
    ],
    "GET monitor/policy-admin/condition-metrics": [
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_can_list_own_condition_metrics",
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_cannot_list_hidden_object_condition_metrics",
        "apps.monitor.tests.test_openapi_policy_admin::test_condition_metrics_forged_team_is_rejected",
    ],
    "POST monitor/policy-admin/preview": [
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_can_preview_own_policy_change",
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_cannot_preview_other_org_policy_change",
        "apps.monitor.tests.test_openapi_policy_admin::test_preview_forged_team_is_rejected",
    ],
    "POST monitor/policy-admin/apply": [
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_can_apply_own_policy_change",
        "apps.monitor.tests.test_openapi_policy_admin::test_api_tenant_cannot_apply_other_org_policy_change",
        "apps.monitor.tests.test_openapi_policy_admin::test_apply_without_confirm_token_is_rejected",
        "apps.monitor.tests.test_openapi_policy_admin::test_apply_forged_team_is_rejected",
    ],
    "POST monitor/metrics/query": [
        "apps.monitor.tests.test_openapi_gateway::test_metric_window_is_scoped_to_tenant",
        "apps.monitor.tests.test_openapi_gateway::test_metric_window_rejects_unsafe_input",
    ],
    "GET monitor/metrics/instant-by-name": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_query_own_metric_instant_by_name",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_query_other_org_metric_by_name",
        "apps.monitor.tests.test_openapi_gateway::test_metric_by_name_rejects_raw_query",
    ],
    "GET monitor/metrics/range-by-name": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_query_other_org_metric_range_by_name",
        "apps.monitor.tests.test_openapi_gateway::test_metric_range_by_name_rejects_window_over_six_hours",
    ],
    "GET monitor/plugins": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_plugins_and_form",
        "apps.monitor.tests.test_openapi_gateway::test_hidden_object_plugins_are_rejected",
    ],
    "GET monitor/plugins/form": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_plugins_and_form",
    ],
    "GET monitor/policy-groups": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_own_policy_groups",
        "apps.monitor.tests.test_openapi_gateway::test_policy_groups_forged_team_is_rejected",
    ],
    "POST monitor/integrations": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_save_integration_for_own_node",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_save_integration_for_other_org_node",
    ],
    "DELETE monitor/integrations": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_delete_own_integration",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_delete_other_org_integration",
        "apps.monitor.tests.test_openapi_gateway::test_delete_integration_forged_team_is_rejected",
    ],
    "POST monitor/cluster-collectors": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_create_kubernetes_collector",
    ],
    "POST monitor/cluster-collectors/install-command": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_generate_other_org_cluster_command",
        "apps.monitor.tests.test_openapi_gateway::test_cluster_command_rejects_k3s_tolerations",
    ],
    "GET monitor/cluster-collectors/status": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_read_other_org_cluster_status",
    ],
    "GET monitor/standalone-policies": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_own_standalone_policies",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_standalone_policies",
        "apps.monitor.tests.test_openapi_gateway::test_standalone_policies_forged_team_is_rejected",
    ],
    "POST monitor/standalone-policies": [
        "apps.monitor.tests.test_openapi_gateway::test_host_policy_creation_rejects_other_organization",
    ],
    "GET monitor/standalone-policies/detail": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_get_own_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_get_other_org_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_standalone_detail_forged_team_is_rejected",
    ],
    "GET monitor/policies/search": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_search_own_policy_by_exact_name",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_search_other_org_policy",
        "apps.monitor.tests.test_openapi_gateway::test_policy_search_forged_team_is_rejected",
    ],
    "GET monitor/condition-metrics": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_list_condition_metrics_without_query",
        "apps.monitor.tests.test_openapi_gateway::test_condition_metrics_forged_team_is_rejected",
    ],
    "POST monitor/standalone-policies/preview-create": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_create_own_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_create_standalone_policy_on_other_org_instance",
        "apps.monitor.tests.test_openapi_gateway::test_preview_create_forged_team_is_rejected",
        "apps.monitor.tests.test_openapi_gateway::test_preview_create_rejects_raw_query",
    ],
    "POST monitor/standalone-policies/apply-create": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_create_own_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_apply_create_forged_team_is_rejected",
    ],
    "POST monitor/standalone-policies/preview-update": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_update_own_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_update_other_org_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_preview_update_forged_team_is_rejected",
    ],
    "POST monitor/standalone-policies/apply-update": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_update_own_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_apply_update_forged_team_is_rejected",
    ],
    "POST monitor/standalone-policies/preview-delete": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_delete_own_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_cannot_delete_other_org_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_preview_delete_forged_team_is_rejected",
    ],
    "POST monitor/standalone-policies/apply-delete": [
        "apps.monitor.tests.test_openapi_gateway::test_api_tenant_can_delete_own_standalone_policy",
        "apps.monitor.tests.test_openapi_gateway::test_apply_delete_forged_team_is_rejected",
    ],
    "GET node/cloud-regions": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_both_tenants_see_the_same_cloud_regions",
        "apps.node_mgmt.tests.test_openapi_gateway::test_cloud_regions_omit_proxy_address",
        "apps.node_mgmt.tests.test_openapi_gateway::test_cloud_regions_forged_team_is_rejected",
    ],
    "GET node/nodes": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_can_list_own_nodes",
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_nodes",
        "apps.node_mgmt.tests.test_openapi_gateway::test_nodes_forged_team_is_rejected",
    ],
    "GET node/packages": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_can_list_packages",
    ],
    "POST node/controllers/install": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_can_install_controller_for_own_node",
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_cannot_install_controller_on_other_org_node",
    ],
    "POST node/controllers/install-command": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_install_command_forged_team_is_rejected",
    ],
    "GET node/install-tasks": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_cannot_read_other_org_install_task",
    ],
    "POST node/collectors/install": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_can_install_collector_on_own_node",
    ],
    "POST node/collectors/operate": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_cannot_operate_other_org_collector",
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_process_stop_does_not_hold_and_component_stop_does",
    ],
    "POST node/collectors/uninstall": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_can_uninstall_collector_on_own_node",
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_cannot_uninstall_collector_on_other_org_node",
    ],
    "POST node/configurations/bind": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_can_bind_configuration_on_own_node",
    ],
    "GET node/nodes/detail": [
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_can_read_own_node_detail",
        "apps.node_mgmt.tests.test_openapi_gateway::test_api_tenant_cannot_read_other_org_node_detail",
        "apps.node_mgmt.tests.test_openapi_gateway::test_node_detail_forged_team_is_rejected",
    ],
    "GET log/groups": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_can_list_own_groups",
        "apps.log.tests.test_openapi_gateway::test_groups_forged_team_is_rejected",
    ],
    "GET log/collect-types": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_can_list_collect_types",
    ],
    "POST log/collect-instances": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_can_create_collect_instance_on_own_node",
        "apps.log.tests.test_openapi_gateway::test_api_tenant_cannot_create_collect_instance_on_other_org_node",
    ],
    "DELETE log/collect-instances": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_can_delete_own_collect_instance",
    ],
    "PUT log/collect-instances/config": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_cannot_update_other_org_collect_config",
    ],
    "POST log/k8s-collectors": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_can_create_log_k8s_collector",
    ],
    "PUT log/k8s-collectors/setting": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_cannot_save_other_org_k8s_setting",
    ],
    "POST log/k8s-collectors/install-command": [
        "apps.log.tests.test_openapi_gateway::test_k8s_command_forged_team_is_rejected",
    ],
    "GET log/k8s-collectors/status": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_cannot_read_other_org_k8s_status",
    ],
    "GET log/search": [
        "apps.log.tests.test_openapi_gateway::test_api_tenant_can_search_own_group",
        "apps.log.tests.test_openapi_gateway::test_api_tenant_cannot_search_other_org_group",
        "apps.log.tests.test_openapi_gateway::test_search_rejects_window_over_one_hour",
        "apps.log.tests.test_openapi_gateway::test_search_truncates_long_message",
    ],
    "GET apm/applications": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_can_list_own_applications",
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_applications",
        "apps.apm.tests.test_openapi_gateway::test_applications_forged_team_is_rejected",
    ],
    "POST apm/applications": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_creates_application_in_own_org",
        "apps.apm.tests.test_openapi_gateway::test_application_create_forged_team_is_rejected",
    ],
    "GET apm/services": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_can_list_own_services",
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_services",
        "apps.apm.tests.test_openapi_gateway::test_services_forged_team_is_rejected",
    ],
    "GET apm/instances": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_can_list_own_instances",
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_cannot_list_other_org_instances",
        "apps.apm.tests.test_openapi_gateway::test_instances_forged_team_is_rejected",
    ],
    "GET apm/services/metrics": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_can_query_own_service_metrics",
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_cannot_query_other_org_service_metrics",
        "apps.apm.tests.test_openapi_gateway::test_service_metrics_reject_window_over_seven_days",
    ],
    "GET apm/traces": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_can_list_own_traces",
        "apps.apm.tests.test_openapi_gateway::test_traces_reject_window_over_one_hour",
    ],
    "GET apm/integration-regions": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_can_list_integration_regions",
    ],
    "POST apm/integration-configs": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_cannot_render_other_org_integration_config",
    ],
    "GET apm/traces/detail": [
        "apps.apm.tests.test_openapi_gateway::test_api_tenant_cannot_read_other_org_trace",
    ],
    "GET system-mgmt/users": [
        "apps.system_mgmt.tests.test_openapi_directory::test_system_tenant_can_read_own_org_users",
        "apps.system_mgmt.tests.test_openapi_directory::test_system_tenant_cannot_read_other_org_users",
        "apps.system_mgmt.tests.test_openapi_directory::test_system_tenant_forged_acting_team_is_rejected",
        "apps.system_mgmt.tests.test_openapi_directory::test_group_id_out_of_scope_is_forbidden",
        "apps.system_mgmt.tests.test_openapi_directory::test_missing_group_id_is_business_rejected",
        "apps.system_mgmt.tests.test_openapi_directory::test_users_exact_query_does_not_leak_invisible_user",
        "apps.system_mgmt.tests.test_openapi_directory::test_users_batch_query_does_not_leak_invisible_users",
        "apps.system_mgmt.tests.test_openapi_directory::test_platform_superuser_reads_all_users_and_full_group_list",
        "apps.system_mgmt.tests.test_openapi_directory::test_app_admin_cannot_read_other_org_users",
    ],
    "GET system-mgmt/groups": [
        "apps.system_mgmt.tests.test_openapi_directory::test_system_tenant_can_read_own_org_groups",
        "apps.system_mgmt.tests.test_openapi_directory::test_system_tenant_cannot_read_other_org_groups",
        "apps.system_mgmt.tests.test_openapi_directory::test_system_tenant_groups_forged_acting_team_is_rejected",
        "apps.system_mgmt.tests.test_openapi_directory::test_archived_group_id_is_business_rejected",
        "apps.system_mgmt.tests.test_openapi_directory::test_scope_root_parent_id_null_and_preserved_across_pages",
        "apps.system_mgmt.tests.test_openapi_directory::test_include_children_does_not_expand_unauthorized_child",
        "apps.system_mgmt.tests.test_openapi_directory::test_superuser_reads_all_active_groups",
        "apps.system_mgmt.tests.test_openapi_directory::test_app_admin_cannot_read_other_org_groups",
    ],
    "GET system-mgmt/notification-channels": [
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_system_tenant_lists_own_external_channels_only",
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_other_org_channels_are_not_listed",
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_forged_acting_team_is_rejected",
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_list_without_channel_permission_is_denied",
    ],
    "POST system-mgmt/notification-channels/send": [
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_system_tenant_sends_through_own_channel",
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_send_other_org_channel_is_forbidden",
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_send_internal_nats_channel_is_rejected",
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_send_recipient_outside_org_is_rejected",
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_send_without_edit_permission_is_denied",
        "apps.system_mgmt.tests.test_openapi_notification_channels::test_send_outside_token_scope_is_denied",
    ],
    "GET system-mgmt/openapi-catalog": [
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_catalog_returns_permission_intersection_without_itself",
    ],
    "GET cmdb/fulltext-search": [
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_cmdb_queries_keep_each_tenant_org",
    ],
    "GET cmdb/fulltext-search/stats": [
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_cmdb_queries_keep_each_tenant_org",
    ],
    "GET cmdb/fulltext-search/by-model": [
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_cmdb_queries_keep_each_tenant_org",
    ],
    "GET cmdb/topo/lite": [
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_cmdb_queries_keep_each_tenant_org",
    ],
    "GET cmdb/topo/expand": [
        "apps.core.openapi.tests.test_opspilot_builtin_queries::test_builtin_cmdb_queries_keep_each_tenant_org",
    ],
}
