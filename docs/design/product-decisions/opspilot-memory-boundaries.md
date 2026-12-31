# 记忆空间与执行身份的边界

记忆归属跟随记忆空间和可信执行身份，不能由模型自行选择其他用户或组织。本文保留旧记忆能力文档的产品取舍，并区分基线 `517f0dbc` 中仍存在的实现与历史引擎方案。

## 空间的身份和配置

个人记忆属于执行用户，身份包含用户名和域。团队记忆属于执行组织。编排中心在本次执行组织内校验记忆空间，自动触发且没有已验证个人身份时只允许组织记忆。定时发布固定执行账号与组织，OpenAPI 和受信任 NATS 调用沿用入口身份。

空间默认使用 local。创建后不能直接更换 `storage_type`，因为改枚举不能迁移已有记忆。外部引擎配置中的敏感字段加密存储，API 返回脱敏配置，编辑页面不以脱敏占位符覆盖真实凭据。配置测试与引擎列表同样需要认证。

当前 `MemorySpaceSerializer` 将原始配置设为只写，再用 `get_masked_config()` 输出。模型仍使用部分前缀加星号的历史展示规则。此规则不允许推广到运行日志，日志中的凭据应直接省略。本文不宣称已修复或全面审计配置显示风险。

## 读写失败不能伪造成有效记忆

原流程选择读失败返回空上下文，异步写失败不阻塞主对话。这个容错决定不等于写入成功，也不能解除权限检查。未知引擎或空间不存在必须可识别，不能自动读取其他空间。删除必须限定实体和空间，不能因缺少 memory_id 越过当前实体删除其他人的记忆。

local 引擎保留最近记忆读取和写入合并的产品语义。无模型配置时可以追加内容，配置模型时可以合并。工作流节点通过统一引擎入口读写，前端根据引擎配置字段渲染表单，必填、默认值、敏感字段和连接失败各自呈现。

## 历史外部引擎方案不等于现有能力

旧文档描述 Mem0、Zep、Custom 三种外部引擎。Mem0 将个人映射为 user_id，组织映射为 `org-<id>`；Zep 用对应会话 ID；Custom 提供读、写、删端点和 Bearer 或自定义头认证。这些描述保留为接口意图，不能据此向用户承诺当前能使用这些引擎。

本次文件枚举发现 `server/apps/opspilot/memory/engines/` 仅有 base、registry、local_engine 和初始化文件，没有三种外部引擎实现。registry 里 SDK 探测代码的存在也不能证明引擎已注册。旧方案把组织 ID 直接映射到外部全局名字，未证明跨租户命名空间隔离，后续恢复此能力必须明确外部租户、项目和实体隔离后再验收。

## 已核对的入口

`server/apps/opspilot/memory/engines/registry.py` 对未注册类型抛出 `ValueError`。`serializers/memory_serializer.py` 拒绝修改已有空间的存储类型，`models/memory_mgmt.py` 负责脱敏配置。回归入口包括 `tests/test_memory_serializer_update.py`、`tests/test_memory_engine_viewset_service.py` 和 `tests/workflow/cases/test_memory_workflow_nodes.py`。上述路径均位于 `server/apps/opspilot/`，本次没有验证外部供应商连通性。
