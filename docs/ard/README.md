# BK-Lite 架构参考

ARD 按代码组织模块入口、数据流和依赖证据。当前代码、配置与测试是事实源。产品承诺和运行规则分别放在产品文档与 `docs/operations/`。

从 [总体架构](overview.md) 选择模块，用 [代码索引](code-index.md) 核对入口及直接静态依赖。跨模块设计和排障按 [架构证据使用指南](architecture-evidence.md) 选择相关图件。

## 模块

| 模块 | 范围 |
|---|---|
| [alerts](modules/alerts.md) | 事件接入、屏蔽与聚合、分派、事故、通知和来源关闭 |
| [apm](modules/apm.md) | 遥测采集、服务目录、Trace 与拓扑、指标读源和策略评估 |
| [cmdb](modules/cmdb.md) | 资产模型、实例关系、采集轮次、图写入与事件补偿 |
| [job-mgmt](modules/job-mgmt.md) | 目标与凭据、脚本、Playbook、文件分发、取消与回调 |
| [log](modules/log.md) | 日志接入、字段提取与查询、策略扫描、通知和关闭 |
| [mlops](modules/mlops.md) | 数据集发布、训练调度、运行状态、模型服务与清理 |
| [monitor](modules/monitor.md) | 监控实例与采集配置、指标授权、策略扫描和来源告警 |
| [node-mgmt](modules/node-mgmt.md) | 控制器安装、节点身份与心跳、配置下发、节点退出与恢复 |
| [operation-analysis](modules/operation-analysis.md) | 画布与数据源、分享身份、报表订阅、渲染与投递 |
| [opspilot](modules/opspilot.md) | 模型接入、会话执行、知识检索、工具调用与记忆 |
| [patch-mgmt](modules/patch-mgmt.md) | 主机与基线、合规评估、风险选择、安装与重启验证 |
| [platform-core](modules/platform-core.md) | 应用装配、请求入口、控制台偏好、启动与就绪 |
| [system-mgmt](modules/system-mgmt.md) | 登录、会话、角色、组织数据范围和网关身份 |
| [rpc](modules/rpc.md) | 进程内调用、NATS 请求与响应、监听器和 JetStream |
| [celery-runtime](modules/celery-runtime.md) | 周期调度、任务路由、队列归属与并发预算 |
| [rum](modules/rum.md) | 浏览器采集、会话与追踪、回放授权、告警和投递 |
| [workflow](modules/workflow.md) | 定义与发布、触发、执行、产物和完成通知 |
| [frontend](modules/frontend.md) | Web 控制台、移动端与嵌入式对话的身份和请求路径 |
| [agents](modules/agents.md) | 控制器安装、采集进程、主机与区域执行、结果回传 |
| [algorithms](modules/algorithms.md) | 训练入口与数据下载、模型产物、服务构建与推理 |
| [infra-deployment](modules/infra-deployment.md) | 部署单元、进程启动、就绪、队列与外部依赖 |

## 图件与历史分析

[交互式图件导航](diagrams/server-module-architecture-hub.html) 保留已有 HTML、JSON 和 PNG。JSON 中的 repository revision 与分析日期是图件的证据基线，迁移不改变图的架构结论。

`current` 图记录生成时现状。`target` 图是演进候选。迁移时只核对模块入口和明确变动，不将旧报告所有风险重新认定为当前缺陷。[分析记录](analysis-roadmap.md) 保留原有范围和依据。

## 开发与评审

1. **开发前**，从上表定位涉及的模块，只读相关章节和直接受影响的相邻模块。对照代码、配置和测试核实当前行为。
2. **交付前**，根据最终差异在同一变更中更新对应模块说明，附上实现和测试依据。例如同步执行改为入队，即使导入关系不变，也要说明由谁执行、何时返回、失败如何处理。新增模块应补齐 `modules/<slug>.md` 和上表入口，移除模块时清理失效引用。只更新受影响的总览和图件，保留历史分析的原始基线。
3. **评审时**，即使变更清单中没有 ARD，也要从代码和配置差异独立追踪受影响的路径，对照模块说明、图件和测试。发现漏更或描述与实现冲突时，指出代码位置、受影响的文档或缺失章节、实际行为和应改内容，要求开发者修正。只读评审不直接改文件。

纯样式调整和未改变上述事实的局部修复无需修改 ARD。不要借机补写无关模块。

## 再生成与校验

在仓库根目录运行 `python3 .github/scripts/generate_ard.py` 更新代码索引。运行 `python3 .github/scripts/generate_ard.py --check` 校验生成结果。索引发现模块、公开入口和直接静态依赖，不证明权限、事务、调用顺序或运行时可用性。

入口或静态依赖变化时重新生成索引，将索引差异纳入同一变更并运行 `--check`。索引通过不能证明模块说明或图件准确。

现行图件受影响时，更新对应 JSON 并重新导出。仓库未锁定渲染器版本，需记录 Archify 版本，人工核对 HTML 和 PNG。无法重新导出时，明确标出过期图件和未验证的内容。
