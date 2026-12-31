# BK-Lite 架构参考

ARD 按代码组织模块入口、数据流和依赖证据。当前代码、配置与测试是事实源。产品承诺和运行规则分别放在产品文档与 `docs/operations/`。

从 [总体架构](overview.md) 选择模块，用 [代码索引](code-index.md) 核对入口及直接静态依赖。跨模块设计和排障按 [架构证据使用指南](architecture-evidence.md) 选择相关图件。

## 模块

| 模块 | 范围 |
|---|---|
| [alerts](modules/alerts.md) | 事件、告警、事故与通知处置 |
| [apm](modules/apm.md) | 遥测服务、策略与事件 |
| [cmdb](modules/cmdb.md) | 资产模型、实例关系与采集 |
| [job-mgmt](modules/job-mgmt.md) | 脚本、Playbook 与作业执行 |
| [log](modules/log.md) | 日志采集、查询与策略 |
| [mlops](modules/mlops.md) | 数据集、训练与模型服务 |
| [monitor](modules/monitor.md) | 监控对象、指标与告警策略 |
| [node-mgmt](modules/node-mgmt.md) | 节点、控制器与采集器配置 |
| [operation-analysis](modules/operation-analysis.md) | 数据源、画布与报表 |
| [opspilot](modules/opspilot.md) | 模型接入、智能体、知识库与记忆 |
| [patch-mgmt](modules/patch-mgmt.md) | 补丁、基线与治理执行 |
| [platform-core](modules/platform-core.md) | 公共模型、认证、RPC 与控制台 |
| [system-mgmt](modules/system-mgmt.md) | 身份、组织、权限与通知渠道 |
| [rum](modules/rum.md) | 真实用户监控、回放与告警 |
| [workflow](modules/workflow.md) | 工作流定义、执行及交付 |
| [frontend](modules/frontend.md) | Web、移动端与嵌入式对话 |
| [agents](modules/agents.md) | 采集、主机执行与安装 |
| [algorithms](modules/algorithms.md) | 训练入口与服务构建 |
| [infra-deployment](modules/infra-deployment.md) | 部署单元、启动与异步队列 |

## 图件与历史分析

[交互式图件导航](diagrams/server-module-architecture-hub.html) 保留已有 HTML、JSON 和 PNG。JSON 中的 repository revision 与分析日期是图件的证据基线，迁移不改变图的架构结论。

`current` 图记录生成时现状。`target` 图是演进候选。迁移时只核对模块入口和明确变动，不将旧报告所有风险重新认定为当前缺陷。[分析记录](analysis-roadmap.md) 保留原有范围和依据。

## 再生成与校验

在仓库根目录运行 `python3 .github/scripts/generate_ard.py` 更新代码索引。运行 `python3 .github/scripts/generate_ard.py --check` 校验生成结果。索引发现模块、公开入口和直接静态依赖，不证明权限、事务、调用顺序或运行时可用性。

修改模块边界或核心流程时，先核对代码索引，再更新对应模块说明及图件 JSON。图件的渲染器与版本未在仓库锁定，已有导出仅修正迁移后的引用路径；不能把仅重跑代码索引视为图件已经同步。需要重新导出时，记录所用 Archify 版本并人工核对 HTML 和 PNG。
