# 统一网关接口清单

本地注册 128 项。以方法和完整相对路径区分，同名读写分别验收。旧列统计目标分支的结构检查问题数。
批次 3 为监控试点，4A 为高风险操作和执行类模块，4B 为其余查询，5 为趋势迁移。
责任模块取自路径首段。内置名单表示 OpsPilot 有调用资格，实际调用人、外部服务和评审结论须另查。风险与验收证据见 [主规格](spec.md)。

| 方法和路径 | 用途 | 类型 | 批次 | 权限位 | 内置名单 | 租户用例数 | 旧问题 | 本次结构检查 |
| --- | --- | --- | --- | --- | --- | ---: | ---: | --- |
| `DELETE alerts/shield` | 按名称删除本人创建的告警屏蔽策略；跨组织与不可见按不存在处理 | 业务操作 | 4A | alarm/shield_strategy-Delete | 否 | 3 | 3 | 通过 |
| `DELETE cmdb/instance` | 删除单个实例（跨组织按不存在处理，组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 业务操作 | 4A | cmdb/asset_info-Delete | 是 | 2 | 4 | 通过 |
| `DELETE cmdb/instance-association` | 删除实例关联（源与目标均须属于绑定组织，组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 业务操作 | 4A | cmdb/asset_info-Delete Associate | 是 | 3 | 6 | 通过 |
| `DELETE log/collect-instances` | 移除本组织日志采集实例及其配置 | 业务操作 | 4A | log/integration_configure-Add | 否 | 1 | 3 | 通过 |
| `DELETE monitor/integrations` | 删除本组织的监控接入实例及其采集配置 | 业务操作 | 4A | monitor/asset-Delete | 否 | 3 | 3 | 通过 |
| `GET alerts/detail` | 按业务告警 ID 查询告警详情 | 详情或状态 | 4B | alarm/Alarms-View | 是 | 3 | 3 | 通过 |
| `GET alerts/events` | 按业务告警 ID 分页查询关联事件 | 分页查询 | 4B | alarm/Alarms-View | 是 | 3 | 6 | 通过 |
| `GET alerts/list` | 分页查询告警列表，筛选与告警中心页面一致 | 分页查询 | 4B | alarm/Alarms-View | 是 | 3 | 20 | 通过 |
| `GET apm/applications` | 分页查询 APM 应用，不含内置应用 | 分页查询 | 4B | apm/applications-View | 否 | 3 | 13 | 通过 |
| `GET apm/instances` | 分页查询 APM 服务实例 | 分页查询 | 4B | apm/integration_instances-View | 否 | 3 | 7 | 通过 |
| `GET apm/integration-regions` | 查询接入页可选云区域 | 分页查询 | 4B | apm/integration_add-View | 否 | 1 | 2 | 通过 |
| `GET apm/services` | 分页查询 APM 服务 | 分页查询 | 4B | apm/services-View | 否 | 3 | 7 | 通过 |
| `GET apm/services/metrics` | 查询服务的请求量、错误率和耗时，时间窗最长 7 天 | 时间窗口 | 4B | apm/services-View | 否 | 3 | 6 | 通过 |
| `GET apm/traces` | 查询调用摘要，时间窗最长 1 小时，单次最多 100 条 | 游标查询 | 4B | apm/traces-View | 否 | 2 | 9 | 通过 |
| `GET apm/traces/detail` | 查询单条调用，跨组织按不存在处理 | 详情或状态 | 4B | apm/traces-View | 否 | 1 | 3 | 通过 |
| `GET cmdb/classifications` | 查询可见模型分类 | 分页查询 | 4B | cmdb/model_management-View | 否 | 3 | 2 | 通过 |
| `GET cmdb/fulltext-search` | 按关键词检索当前组织可见实例 | 分页查询 | 4B | cmdb/search-View | 是 | 1 | 4 | 通过 |
| `GET cmdb/fulltext-search/by-model` | 按模型分页返回关键词命中的实例 | 分页查询 | 4B | cmdb/search-View | 是 | 1 | 8 | 通过 |
| `GET cmdb/fulltext-search/stats` | 统计关键词命中的模型数量 | 分页查询 | 4B | cmdb/search-View | 是 | 1 | 4 | 通过 |
| `GET cmdb/instance` | 查询单个实例（跨组织按不存在处理，组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 详情或状态 | 4B | cmdb/asset_info-View | 是 | 3 | 4 | 通过 |
| `GET cmdb/instance-associations` | 查询实例关联（跨组织按不存在处理，组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 分页查询 | 4B | cmdb/asset_info-View | 是 | 3 | 4 | 通过 |
| `GET cmdb/instances` | 分页查询实例 | 分页查询 | 4B | cmdb/asset_info-View | 是 | 6 | 8 | 通过 |
| `GET cmdb/model` | 查询模型详情 | 详情或状态 | 4B | cmdb/model_management-View | 是 | 3 | 3 | 通过 |
| `GET cmdb/model-associations` | 查询模型关联定义 | 分页查询 | 4B | cmdb/model_management-View | 是 | 3 | 3 | 通过 |
| `GET cmdb/model-attributes` | 查询模型属性定义 | 分页查询 | 4B | cmdb/model_management-View | 是 | 3 | 3 | 通过 |
| `GET cmdb/models` | 查询可见模型列表 | 分页查询 | 4B | cmdb/model_management-View | 是 | 3 | 2 | 通过 |
| `GET cmdb/module-data` | cmdb 实例模块数据 | 分页查询 | 4B | 未声明，核查业务授权 | 否 | 4 | 10 | 通过 |
| `GET cmdb/topo/expand` | 从指定实例继续展开拓扑 | 详情或状态 | 4B | cmdb/asset_info-View | 是 | 1 | 5 | 通过 |
| `GET cmdb/topo/lite` | 查询实例周围的轻量拓扑 | 详情或状态 | 4B | cmdb/asset_info-View | 是 | 1 | 4 | 通过 |
| `GET job-mgmt/job-detail` | 查询作业执行详情（跨组织与不存在统一按不存在返回；组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 详情或状态 | 4A | job/job_record-View | 是 | 3 | 3 | 通过 |
| `GET log/collect-types` | 分页查询日志采集类型及接入要填写的字段 | 分页查询 | 4B | log/integration_list-View | 否 | 1 | 6 | 通过 |
| `GET log/groups` | 分页查询日志分组 | 分页查询 | 4B | log/grouping-View | 是 | 2 | 6 | 通过 |
| `GET log/k8s-collectors/status` | 检查日志 Kubernetes 采集是否已经上报 | 详情或状态 | 4B | log/integration_list-View | 否 | 1 | 3 | 通过 |
| `GET log/search` | 游标检索日志，窗口最长 1 小时，每页最多 100 条，单次窗口最多读取 10000 条，正文截断 | 游标查询 | 4B | log/search-View | 是 | 4 | 6 | 通过 |
| `GET monitor/cluster-collectors/status` | 检查 Kubernetes 或 K3s 采集是否已经上报；kubernetes 要带监控对象 | 详情或状态 | 4B | monitor/integration_configure-View | 否 | 1 | 5 | 通过 |
| `GET monitor/condition-metrics` | 查询监控对象上可用来编写告警条件的指标，不含查询语句 | 分页查询 | 3 | monitor/strategy_list-View | 否 | 2 | 4 | 通过 |
| `GET monitor/hosts/snapshot` | 查询主机资源快照 | 时间窗口 | 4B | monitor/view_list-View | 是 | 2 | 6 | 通过 |
| `GET monitor/hosts/top` | 按明确起止时间排主机资源 | 时间窗口 | 4B | monitor/view_list-View | 是 | 2 | 7 | 通过 |
| `GET monitor/instances` | 分页查询监控实例 | 分页查询 | 4B | monitor/asset-View | 是 | 3 | 7 | 通过 |
| `GET monitor/instances/metrics` | 查询一个监控实例上的指标 | 分页查询 | 4B | monitor/view_list-View | 是 | 2 | 9 | 通过 |
| `GET monitor/metrics` | 分页查询监控对象的指标定义，不含查询语句 | 分页查询 | 4B | monitor/view_list-View | 是 | 2 | 7 | 通过 |
| `GET monitor/metrics/history` | 按时间窗口和授权实例分页查询指标历史采样点 | 分页查询 | 5 | monitor/view_list-View | 是 | 3 | 新增 | 通过 |
| `GET monitor/metrics/instant` | 查询监控实例的指标当前值 | 详情或状态 | 4B | monitor/view_list-View | 是 | 3 | 4 | 通过 |
| `GET monitor/metrics/instant-by-name` | 按实例名和指标名查询当前值 | 详情或状态 | 4B | monitor/view_list-View | 否 | 3 | 5 | 通过 |
| `GET monitor/metrics/range` | 查询监控实例的指标曲线，时间窗最长 6 小时 | 时间窗口 | 3 | monitor/view_list-View | 是 | 3 | 9 | 通过 |
| `GET monitor/metrics/range-by-name` | 按实例名和指标名查询曲线，时间窗最长 6 小时 | 时间窗口 | 4B | monitor/view_list-View | 否 | 2 | 8 | 通过 |
| `GET monitor/objects` | 分页查询可见监控对象（监控对象是平台目录，各组织看到同一份可见对象；调用仍须绑定组织） | 分页查询 | 4B | monitor/object-View | 是 | 3 | 6 | 通过 |
| `GET monitor/plugins` | 分页查询监控对象下可接入的插件（监控对象是平台目录，各组织看到同一份可见对象；调用仍须绑定组织） | 分页查询 | 4B | monitor/integration_list-View | 否 | 2 | 7 | 通过 |
| `GET monitor/plugins/form` | 查询插件接入配置页要填写的采集参数，不含查询语句（监控对象是平台目录，各组织看到同一份可见对象；调用仍须绑定组织） | 详情或状态 | 4B | monitor/integration_configure-View | 否 | 1 | 3 | 通过 |
| `GET monitor/policies` | 分页查询监控策略，不含策略组内规则 | 分页查询 | 4B | monitor/strategy_list-View | 否 | 3 | 7 | 通过 |
| `GET monitor/policies/search` | 按精确名称查询监控策略，同名返回多条 | 分页查询 | 4B | monitor/strategy_list-View | 否 | 3 | 4 | 通过 |
| `GET monitor/policy-admin/condition-metrics` | 列出某个监控对象上可以用来编写告警条件的指标，不含查询语句 | 分页查询 | 3 | monitor/strategy_list-View | 是 | 3 | 3 | 通过 |
| `GET monitor/policy-admin/group` | 查看一个策略组的规则、检测频率和通知 | 详情或状态 | 4B | monitor/strategy_list-View | 是 | 3 | 3 | 通过 |
| `GET monitor/policy-admin/groups` | 列出当前组织可见的监控策略组，不含规则正文 | 分页查询 | 4B | monitor/strategy_list-View | 是 | 3 | 7 | 通过 |
| `GET monitor/policy-admin/instance-policy` | 查看一台实例所在的策略组和覆盖它的单策略 | 详情或状态 | 4B | monitor/strategy_list-View | 是 | 3 | 3 | 通过 |
| `GET monitor/policy-admin/standalone-policies` | 列出单策略。组内规则不在这里 | 分页查询 | 4B | monitor/strategy_list-View | 是 | 3 | 8 | 通过 |
| `GET monitor/policy-admin/standalone-policy` | 查看一条单策略的告警条件。组内规则拒绝并带回策略组编号 | 详情或状态 | 4B | monitor/strategy_list-View | 是 | 3 | 3 | 通过 |
| `GET monitor/policy-alerts/active` | 查询仍在活动的策略告警 | 分页查询 | 4B | monitor/view_list-View | 是 | 2 | 11 | 通过 |
| `GET monitor/policy-alerts/segments` | 查询策略告警时间段 | 分页查询 | 4B | monitor/view_list-View | 是 | 2 | 15 | 通过 |
| `GET monitor/policy-groups` | 分页查询监控对象在本组织下的策略组，只读且不创建默认组 | 分页查询 | 4B | monitor/strategy_list-View | 否 | 2 | 8 | 通过 |
| `GET monitor/standalone-policies` | 分页查询单策略，不含策略组内规则 | 分页查询 | 4B | monitor/strategy_list-View | 否 | 3 | 9 | 通过 |
| `GET monitor/standalone-policies/detail` | 按 policy_id 查询单策略告警条件 | 详情或状态 | 4B | monitor/strategy_list-View | 否 | 3 | 4 | 通过 |
| `GET node/cloud-regions` | 分页查询云区域（云区域是平台目录，不按组织拆分；调用仍须绑定组织） | 分页查询 | 4A | node/cloud_region_list-View | 否 | 3 | 6 | 通过 |
| `GET node/install-tasks` | 查询控制器或采集器安装进度，只返回本组织节点 | 批量回执 | 4A | node/cloud_region_node-Edit | 否 | 1 | 4 | 通过 |
| `GET node/nodes` | 分页查询节点及采集器、控制器状态 | 分页查询 | 4A | node/cloud_region_node-View | 否 | 3 | 7 | 通过 |
| `GET node/nodes/detail` | 查询单个节点（跨组织按不存在处理，组织口径：API 令牌绑定组织精确匹配，不级联子组织；在线状态与节点列表一致，按 60 秒内心跳判断；采集器状态与列表展示口径一致） | 详情或状态 | 4A | node/cloud_region_node-View | 否 | 3 | 3 | 通过 |
| `GET node/packages` | 分页查询可安装的控制器或采集器安装包，不能上传或删除 | 分页查询 | 4A | node/cloud_region_node-Edit | 否 | 1 | 8 | 通过 |
| `GET patch-mgmt/module-data` | 数据权限规则可选的补丁管理实例 | 分页查询 | 4A | 未声明，核查业务授权 | 否 | 3 | 8 | 通过 |
| `GET system-mgmt/groups` | 分页查询组织目录 | 分页查询 | 4A | system-manager/user_group-View | 否 | 8 | 7 | 通过 |
| `GET system-mgmt/notification-channels` | 分页查询当前组织可外部投递的通知渠道。普通渠道和 IM 应用通知一起返回，用 channel_type 区分，IM 应用通知的值是 im_notification。每条渠道的 send_parameters 说明投递接口要传的字段，渠道类型不同，标题是否生效、接收人怎么填会不一样。渠道实例以本接口实时返回为准，新增或停用渠道不新增、不删除网关路径。不返回连接配置。NATS 等内部通道不在此目录。组织口径：系统令牌授权范围为单个 Acting-Team；不传 group_id 时从该组织查起；include_children 默认 false，为 true 时只加入执行身份有权访问的子组织。平台超管（内置 admin 或 system-manager 的 admin，含组织继承角色）不受该范围限制，不传 group_id 时返回全部活动组织与全部用户 | 分页查询 | 4A | system-manager/channel_list-View | 否 | 4 | 25 | 通过 |
| `GET system-mgmt/openapi-catalog` | 查询当前调用人可用的 OpsPilot 内置接口，传入 page 或 page_size 时分页 | 分页查询 | 4A | 未声明，核查业务授权 | 是 | 1 | 2 | 通过 |
| `GET system-mgmt/users` | 分页查询用户目录 | 分页查询 | 4A | system-manager/user_group-View | 否 | 9 | 12 | 通过 |
| `POST alerts/acknowledge` | 按业务告警 ID 认领告警 | 业务操作 | 4A | alarm/Alarms-Edit | 否 | 3 | 3 | 通过 |
| `POST alerts/assign` | 按业务告警 ID 分派告警 | 业务操作 | 4A | alarm/Alarms-Edit | 否 | 3 | 5 | 通过 |
| `POST alerts/batch-action` | 按业务告警 ID 批量操作告警 | 业务操作 | 4A | alarm/Alarms-Edit | 否 | 3 | 7 | 通过 |
| `POST alerts/close` | 按业务告警 ID 关闭告警；待响应/处理中可关，不校验是否处理人 | 业务操作 | 4A | alarm/Alarms-Edit | 否 | 3 | 4 | 通过 |
| `POST alerts/reassign` | 按业务告警 ID 转派告警 | 业务操作 | 4A | alarm/Alarms-Edit | 否 | 3 | 5 | 通过 |
| `POST alerts/shield-create` | 创建告警屏蔽策略，归属当前认证用户 | 业务操作 | 4A | alarm/shield_strategy-Add | 否 | 3 | 7 | 通过 |
| `POST alerts/shield-operate` | 启用或停用本人创建的告警屏蔽策略 | 业务操作 | 4A | alarm/shield_strategy-Edit | 否 | 3 | 4 | 通过 |
| `POST apm/applications` | 在接入页创建应用，并绑定令牌所在组织 | 业务操作 | 4A | apm/applications-Operate | 否 | 2 | 9 | 通过 |
| `POST apm/integration-configs` | 按语言、运行时、服务名和云区域生成接入配置，不保存 | 业务操作 | 4A | apm/integration_add-View | 否 | 1 | 12 | 通过 |
| `POST cmdb/instance-associations` | 创建实例关联（源与目标均须属于绑定组织，组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 业务操作 | 4A | cmdb/asset_info-Add Associate | 是 | 2 | 7 | 通过 |
| `POST cmdb/instance-batch-create` | 批量创建实例，组织归属强制为令牌绑定组织 | 业务操作 | 4A | cmdb/asset_info-Add | 否 | 3 | 4 | 通过 |
| `POST cmdb/instance-batch-delete` | 批量删除实例（跨组织按不存在处理，组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 业务操作 | 4A | cmdb/asset_info-Delete | 是 | 3 | 4 | 通过 |
| `POST cmdb/instance-batch-update` | 批量更新实例（跨组织按不存在处理，组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 业务操作 | 4A | cmdb/asset_info-Edit | 是 | 3 | 5 | 通过 |
| `POST cmdb/instance-create` | 创建实例，组织归属强制为令牌绑定组织 | 业务操作 | 4A | cmdb/asset_info-Add | 是 | 5 | 4 | 通过 |
| `POST job-mgmt/executions` | 列出活动组织里当前用户能看到的作业历史，默认最近 7 天，不带脚本输出 | 游标查询 | 4A | job/job_record-View | 是 | 3 | 8 | 通过 |
| `POST job-mgmt/file-distribute` | 提交文件分发作业。已上传文件只传 file_keys；从源主机拉取不要传 file_keys，节点管理传 source_node_ids，目标管理传 source_target_ids，并传 source_file_path。target_source=node_mgmt 时 target_list 只填 node_id，manual 时只填 target_id。字段或来源不匹配返回 SCHEMA_INVALID，目标不在授权组织返回 TEAM_OUT_OF_SCOPE，源路径或同机单源不合法返回 BUSINESS_REJECTED | 业务操作 | 4A | job/file_dist-Add | 是 | 3 | 6 | 通过 |
| `POST job-mgmt/job-status` | 批量查询作业状态（跨组织任务按不存在返回；组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 批量回执 | 4A | job/job_record-View | 是 | 3 | 3 | 通过 |
| `POST job-mgmt/playbook-execute` | 提交 Playbook 执行。不传版本时使用当前版本 | 业务操作 | 4A | job/quick_exec-Add | 是 | 3 | 14 | 通过 |
| `POST job-mgmt/playbooks` | 列出当前组织的 Playbook，不返回文件内容 | 分页查询 | 4A | job/playbook_library-View | 是 | 3 | 7 | 通过 |
| `POST job-mgmt/script` | 查询一个脚本的参数定义，不返回脚本正文 | 详情或状态 | 4A | job/script_library-View | 是 | 3 | 3 | 通过 |
| `POST job-mgmt/script-execute` | 提交脚本执行作业 | 业务操作 | 4A | job/quick_exec-Add | 是 | 3 | 15 | 通过 |
| `POST job-mgmt/script-execute-async` | 异步提交脚本执行，完成后经网关回调调用方 | 异步执行 | 4A | job/quick_exec-Add | 是 | 3 | 22 | 通过 |
| `POST job-mgmt/scripts` | 分页查询当前授权组织的脚本库作业（不含脚本内容；组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 分页查询 | 4A | job/script_library-View | 是 | 3 | 15 | 通过 |
| `POST job-mgmt/target-search` | 按名称或 IP 搜索当前可见组织的作业目标和节点目标 | 游标查询 | 4A | job/target-View | 是 | 3 | 8 | 通过 |
| `POST job-mgmt/targets` | 分页列出当前可见组织的目标 | 游标查询 | 4A | job/target-View | 是 | 3 | 8 | 通过 |
| `POST job-mgmt/targets-v2` | 按调用方授权组织键集分页查询作业目标（最多 100 条） | 游标查询 | 4A | job/target-View | 否 | 3 | 8 | 通过 |
| `POST log/collect-instances` | 在本组织节点上创建日志采集实例和配置并下发 | 业务操作 | 4A | log/integration_configure-Add | 否 | 2 | 5 | 通过 |
| `POST log/k8s-collectors` | 在日志 Kubernetes 接入向导中创建采集实例 | 业务操作 | 4A | log/integration_configure-Add | 否 | 1 | 5 | 通过 |
| `POST log/k8s-collectors/install-command` | 生成复制到集群执行的日志采集安装命令 | 业务操作 | 4A | log/integration_configure-Add | 否 | 1 | 9 | 通过 |
| `POST monitor/cluster-collectors` | 在 Kubernetes 或 K3s 接入向导中创建采集实例，collector_type 取 kubernetes 或 k3s | 业务操作 | 4A | monitor/integration_configure-Add | 否 | 1 | 7 | 通过 |
| `POST monitor/cluster-collectors/install-command` | 生成复制到集群执行的安装命令；k3s 同时返回卸载命令，且不接受镜像仓库前缀和容忍度 | 业务操作 | 4A | monitor/integration_configure-Add | 否 | 2 | 10 | 通过 |
| `POST monitor/integrations` | 保存主机、SNMP 或脚本接入：创建实例、写入采集参数、按选择加入策略组并下发 | 业务操作 | 4A | monitor/integration_configure-Add | 否 | 2 | 11 | 通过 |
| `POST monitor/policy-admin/apply` | 按预览时的同一份 action、payload 和 confirm_token 保存监控策略 | 业务操作 | 4A | monitor/strategy_list-Add,strategy_list-Edit,strategy_list-Delete | 是 | 4 | 5 | 通过 |
| `POST monitor/policy-admin/preview` | 预览一次监控策略修改，不保存，并返回 confirm_token | 预览 | 4A | monitor/strategy_list-Add,strategy_list-Edit,strategy_list-Delete | 是 | 3 | 4 | 通过 |
| `POST monitor/standalone-policies` | 给当前组织的一台主机创建单告警策略，指标必须已存在，其余检测项使用产品默认值 | 业务操作 | 4A | monitor/strategy_list-Add | 否 | 1 | 7 | 通过 |
| `POST monitor/standalone-policies/apply-create` | 用预览令牌新建单策略 | 业务操作 | 4A | monitor/strategy_list-Add | 否 | 2 | 5 | 通过 |
| `POST monitor/standalone-policies/apply-delete` | 用预览令牌删除单策略 | 业务操作 | 4A | monitor/strategy_list-Delete | 否 | 2 | 5 | 通过 |
| `POST monitor/standalone-policies/apply-update` | 用预览令牌修改单策略 | 业务操作 | 4A | monitor/strategy_list-Edit | 否 | 2 | 5 | 通过 |
| `POST monitor/standalone-policies/preview-create` | 预览新建单策略，返回一次性 confirm_token，不落库 | 预览 | 4A | monitor/strategy_list-Add | 否 | 4 | 4 | 通过 |
| `POST monitor/standalone-policies/preview-delete` | 预览删除单策略，返回一次性 confirm_token，不落库 | 预览 | 4A | monitor/strategy_list-Delete | 否 | 3 | 4 | 通过 |
| `POST monitor/standalone-policies/preview-update` | 预览修改单策略，返回一次性 confirm_token，不落库 | 预览 | 4A | monitor/strategy_list-Edit | 否 | 3 | 4 | 通过 |
| `POST node/collectors/install` | 在已有节点上安装采集器并返回任务号 | 业务操作 | 4A | node/cloud_region_node-OperateCollector | 否 | 1 | 4 | 通过 |
| `POST node/collectors/operate` | 操作本组织节点上的采集器。start/stop/restart 只动进程；start_component 恢复下发，stop_component 留下暂不下发 | 业务操作 | 4A | node/cloud_region_node-OperateCollector | 否 | 2 | 5 | 通过 |
| `POST node/collectors/uninstall` | 卸载本组织节点上的采集器并返回任务号 | 业务操作 | 4A | node/cloud_region_node-OperateCollector | 否 | 2 | 4 | 通过 |
| `POST node/configurations/bind` | 把采集配置绑定到本组织节点并下发 | 业务操作 | 4A | node/cloud_region_node-EditMainConfiguration | 否 | 1 | 4 | 通过 |
| `POST node/controllers/install` | 远程安装控制器并返回任务号；目标组织强制为令牌绑定组织 | 业务操作 | 4A | node/cloud_region_node-Edit | 否 | 2 | 20 | 通过 |
| `POST node/controllers/install-command` | 生成在目标主机上手动安装控制器的命令 | 业务操作 | 4A | node/cloud_region_node-Edit | 否 | 1 | 9 | 通过 |
| `POST system-mgmt/notification-channels/send` | 按通知渠道目录中的 channel_id 和 channel_type 投递一条消息。channel_type 必填，取目录返回的原值。im_notification 投递 IM 应用通知，其他值投递对应的普通渠道。recipient_mode=system_user 时 receivers 为用户目录中的用户 ID 字符串；recipient_mode=free_text 时 receivers 为渠道侧接收人名。短信和语音使用 template_params 传递模板变量。渠道登记了变量时必须传：阿里云传 JSON 对象，键与渠道参数名一致；腾讯云传字符串数组，长度和顺序与渠道参数一致。值必须是非空字符串。没有登记变量时省略或传空，传入变量会在本地被拒绝。邮件等其他渠道可以不传，传了也会被忽略。邮件渠道可以省略附件。attachments 是最多 1 个对象的数组，每个对象只有 filename 和 content。content 为标准 base64，不超过 2.5 MiB。其他渠道忽略附件。不投递内部 NATS 通道。组织口径：系统令牌授权范围为单个 Acting-Team；不传 group_id 时从该组织查起；include_children 默认 false，为 true 时只加入执行身份有权访问的子组织。平台超管（内置 admin 或 system-manager 的 admin，含组织继承角色）不受该范围限制，不传 group_id 时返回全部活动组织与全部用户 | 业务操作 | 4A | system-manager/channel_list-Edit | 否 | 6 | 16 | 通过 |
| `POST workflow/execute-async` | 异步启动编排中心已发布流程，完成后经网关回调调用方 | 异步执行 | 4A | workflow/workflow-Execute | 否 | 3 | 11 | 通过 |
| `POST workflow/trigger` | 使用已配置 Webhook 触发器启动编排中心流程 | 业务操作 | 4A | workflow/workflow-Execute | 否 | 1 | 5 | 通过 |
| `POST workflow/webhook-test` | 向编排中心 Webhook 临时监听会话发送测试请求 | 业务操作 | 4A | workflow/workflow-Execute | 否 | 1 | 4 | 通过 |
| `POST workflow/workflows` | 分页查询当前授权组织已发布且启用的编排中心流程 | 分页查询 | 4A | 未声明，核查业务授权 | 否 | 3 | 13 | 通过 |
| `PUT alerts/shield` | 按名称修改本人创建的告警屏蔽策略 | 业务操作 | 4A | alarm/shield_strategy-Edit | 否 | 3 | 6 | 通过 |
| `PUT cmdb/instance` | 更新单个实例（原 REST PATCH；跨组织按不存在处理，组织口径：API 令牌绑定组织精确匹配，不级联子组织） | 业务操作 | 4A | cmdb/asset_info-Edit | 是 | 2 | 5 | 通过 |
| `PUT log/collect-instances/config` | 修改本组织日志采集配置并重新下发 | 业务操作 | 4A | log/integration_configure-Add | 否 | 1 | 6 | 通过 |
| `PUT log/k8s-collectors/setting` | 保存日志 Kubernetes 采集范围，例如命名空间和容器日志路径 | 业务操作 | 4A | log/integration_configure-Add | 否 | 1 | 12 | 通过 |
