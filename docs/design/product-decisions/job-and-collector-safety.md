# 作业文件、执行器与采集部署的安全边界

本文保存原作业和采集能力文档中不能从正常路径推断的验收边界。基线为 `517f0dbc`，不作为本次已经完成安全验收的声明。

## 归档在读取前限制资源

Playbook 上传、升级、预览和中继都受归档原始大小、成员数量、单成员大小、总展开大小约束。不能先把整包加载进内存再判超限。上传准入检查不能替代执行时检查已有存储对象。对象存储到 NATS 对象存储的中继保持流式传输。

解压同时拒绝路径穿越、绝对路径和符号链接成员。预览先校验 Playbook 查看权限和归档资源限制，再读取指定成员。单文件预览上限为 1 MiB，二进制文件拒绝预览。缺失路径、文件不存在、路径非法和文件超限要返回可区分的失败。预览失败不能导致执行或写入归档。

## 执行状态和凭据分别处理

子进程 stdout 与 stderr 的合计保留量在持久化前受字节上限约束。截断必须显式标记，并保留部分输出的元信息。回调复用已截断结果，不能从原始输出重新生成无界 payload。

工作队列、重试队列和死信队列使用一致的敏感字段规则。主机密码、私钥正文和私钥口令不能明文进入队列。死信只保留脱敏摘要，不能附原始消息体。执行阶段仍须获得所需凭据，不能以删除凭据导致执行失效来代替安全处理。

本地 `task_state` 仅清理超过独立保留期的终态记录，且回调已发送、无需发送或已耗尽重试。排队、执行中、回调待发及近期终态继续可查。作业、补丁、节点引导和 stargazer 共用既有 `success`、`error`、`result`、`result_summary`，执行器私有诊断不能擅自加入公共回调结构。

Shell 脚本默认 bash，白名单内的首行 Shebang 优先。未知解释器回退既有映射，不扩展为任意命令执行入口。sidecar 与 ansible 两条路径保持相同选择结果。作业详情仅在 pending/running 期间每五秒刷新，进入终态或离开页面后停止。

分发文件默认保留七天。永久保存只属于对外上传能力，内部上传仍创建临时文件。清理任务跳过永久文件；永久表示不自动过期，不表示不能由授权调用方删除。旧文档中的散落 open API 路径属于历史接口记录，不构成新增绕过统一网关端点的授权。

## Kubernetes 部署尊重集群边界

`resource` 是 webhookd 的独立采集类型。资源链路与指标链路可以独立部署，合并部署时共享 kube-state-metrics 定义一致，不依赖 apply 顺序。资源专属组件使用独立名称。ClusterRole 与 ClusterRoleBinding 使用 `bk-lite-` 前缀且不带 namespace，不能覆盖集群已有监控栈的同名 RBAC。

DaemonSet tolerations 是管理员明确输入，允许有 key 的 `NoSchedule` 或 `NoExecute`，可选 value。无 key 通配容忍和未知字段应整体拒绝。省略或 null 使用 control-plane 与 master 的两个精确默认项，空数组表示无容忍。key/value 引号化，禁止模板保留标记 `__`，容忍项最后替换，避免 YAML 隐式类型和二次模板替换放大权限。

Deployment 不继承 DaemonSet 容忍。单节点控制平面污点由集群管理员处理，产品不能默认绕过调度隔离。dist 静态清单使用两个精确默认项，K3S 策略另行维护。

## 核对入口与验证范围

`agents/ansible-executor/service/nats_service.py` 已读取终态保留配置并携带 `output_truncated`，`service/task_store_sanitization.py` 承担持久化脱敏。可查同目录下的 `tests/test_task_store.py`、`tests/test_nats_service.py` 和 `tests/test_ansible_runner.py`。归档回归入口是 `server/apps/job_mgmt/tests/test_uncovered_archive_contracts.py`，调度准入回归入口是 `agents/webhookd/infra/tests/test_kubernetes_tolerations_render.py`。本次没有执行目标主机动作或应用 Kubernetes 清单。

## 执行时重新取得授权

作业目标保存系统凭据的绑定。交互作业重跑按本次操作者授权，Worker 在派发时重新检查当前权限、目标所属组织和凭据状态。轮换对后续派发生效，不能沿用上次成功的登录材料。定时任务使用锁内核定的单一团队，创建者离线不影响调度。网关须提供可信的人员和唯一组织，仅自报团队的旧请求不能派发到仓库目标。[授权和轮换](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/job-target-system-credentials/spec.md#L14-L23)

批量调整目标组织时，先固定勾选的 ID，换筛选或活动组织就重选。移除会使目标失去最后一个组织时，管理员只能取消或明确排除这些目标。提交时重查最新归属与权限，预览过期要再次确认，组织归属和授权投影必须一起变更。[防止选择漂移](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/job-target-batch-organizations/spec.md#L5-L13)

## 节点退出不等于资产删除

节点离线时保留配置和告警检测。删除节点或远程卸载后，关联监控主机进入停采待处理，保留原实例和配置，排除无数据告警。相同身份再次上报时尝试接回，关联冲突不阻断心跳。没有身份依据时不能编造节点，也不能用旧版软删除流程代替停采。[重连](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/node-exit-monitor-parking/spec.md#L3-L15) [检测边界](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/node-exit-monitor-parking/spec.md#L22-L46)

内置采集器模板刷新与首次配置补齐分开。只刷新默认运行采集器已经存在的预置配置。没有可渲染模板、无绑定节点或节点所在区域及容器类型不一致时保留原正文。刷新不得借机补建配置、改用户配置或重启采集器。[预置配置边界](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/builtin-collector-preset-refresh/spec.md#L40-L59)

## 安装包保留范围

版本清理须显式启用。各架构分组独立排序，人工上传与不可解析版本不删除，也不占最近 N 个版本的名额。本次版本、未终结任务、活跃批量安装、尚可能有效的手工安装和当前导入的采集器版本另行保护。未知任务状态按未终结处理。仅因节点正在运行某版本，不额外保护其安装包。清理不会停止节点，但可能失去重装或回退到该版本的能力。[启用条件](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/package-version-retention/spec.md#L20-L24) [保留取舍](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/package-version-retention/spec.md#L35-L66) [本地验证](../../validation/package-version-retention-local.md)

## 补丁周期评估通知

全局周期评估在任务创建时冻结通知规则，调度使用保存者在系统管理中的时区。关闭调度保留配置。手工、基线变更和治理后评估不触发这套通知。有不合规或评估失败主机才按渠道汇总，全部合规保持静默。NATS 由渠道能力区分标准告警事件与普通消息，不能凭类型混用。投递失败可有限补偿，不能改写评估结果。[通知边界](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/patch-periodic-assessment-notification/spec.md#L7-L19)
