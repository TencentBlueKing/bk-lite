# CMDB 自动关联按标签 key 匹配

Status: implemented

## Problem Statement

K8S 工作负载、云主机等资产的业务身份写在 `tag` 里（例如 `app_kubernetes_io_name=order-api`），而 CMDB 应用实例的身份是普通字段（名称、环境、集群）。现有自动关联只支持「源字段整值 = 目标字段整值」，并且明确禁止标签类型参与匹配。管理员无法配置「应用字段等于目标某一标签 key 的值」来自动建关系，只能手工挂，也无法在发布后随采集对账。

## Solution

在现有模型自动关联规则上增加一种匹配方式：源模型的普通字段，等于目标模型 `tag` 字段中指定 key 的值。一条规则仍可配置多条匹配对，全部成立才命中（AND）。关系类型、启停、异步对账、只收敛本规则自动边，全部沿用现能力。K8S 场景使用官方种子预置的 `应用 --run--> k8s_workload`（`application_run_k8s_workload`，映射 `n:n`），再用本规则把应用挂到工作负载；Pod 不写这条边，继续沿已有 `pod group workload` 继承。

## User Stories

1. As a CMDB 管理员, I want 在自动关联规则里把应用的普通字段对到目标实例 tag 的某个 key, so that 不必先给应用打一套 K8S 标签也能自动挂工作负载或云资源。
2. As a CMDB 管理员, I want 一条规则里配置 1 到多条匹配对且全部满足才建边, so that 我可以用「应用名标签 + 环境 + 集群」避免把 test 或其它集群的同名负载卷进来。
3. As a CMDB 管理员, I want 同一条规则命中多个工作负载, so that 一个应用下的 api 与 worker 只要标签符合都会挂上，而不是被当成歧义丢掉。
4. As a CMDB 管理员, I want 目标没有该 key、值为空、或源字段为空时不命中, so that 没打标的资产不会被通配进应用。
5. As a CMDB 管理员, I want 填写 `app.kubernetes.io/name` 这类原始 Label 名时规则仍能对上采集写入的 tag, so that 我不用先记住 kube-state-metrics 把 `.` `/` `-` 洗成 `_`。
6. As a CMDB 管理员, I want 保存、启用、禁用规则后仍走现有异步全量回填和清理, so that 标签匹配与字段匹配是同一套运维体验。
7. As a CMDB 管理员, I want 手工挂上的关系不被这条规则删掉, so that 自动对账只动它自己建的边。
8. As a CMDB 管理员, I want 列表和编辑页能看出某条匹配对用的是哪个标签 key, so that 回看规则时知道对的不是整个 tag 字段。

## Implementation Decisions

### 放在哪

- 只扩展自动关联规则的匹配对，不新增关系类型，不新开 K8S 专用映射器。
- 规则仍然依附已有模型关系。官方模型种子预置 `application --run--> k8s_workload`（`application_run_k8s_workload`），映射 `n:n`（与 `application_run_host` 相同，工作负载可挂多个应用），快捷筛选打开。不预置自动关联规则和推荐标签 key。
- 告警丰富、影响拓扑、服务树不改。应用一旦 `run` 到工作负载，现有 `application --run/connect--> *` 与 `pod group workload` 即可走到 Pod。

### 匹配对形状

每条匹配对在现有 `src_field_id`、`dst_field_id`、`matching_rule` 上增加可选 `dst_tag_key`。

- 目标字段类型为 `tag` 时：`dst_tag_key` 必填；源字段类型必须是 `str`；`matching_rule` 只允许 `exact`（缺省即 exact）。
- 目标字段不是 `tag` 时：禁止带 `dst_tag_key`；行为与今天完全一致（类型必须相同，标签/枚举/表格/组织/用户仍不可作为源，也不可作为无 key 的目标）。
- 源字段类型为 `tag` 时拒绝。本期不做标签对标签（方案 B）。
- 同一规则内，去重键改为 `(src_field_id, dst_field_id, dst_tag_key)`，从而允许两条匹配对都指向同一个 `tag` 字段、但 key 不同（例如 `inst_name → tag[app]` 与 `env → tag[env]`）。
- 多匹配对仍是 AND。OR 靠另建一条规则，不在一条规则里混。

### 取值与比较

- 实例 `tag` 仍是 `["key:value", ...]`，key/value 内冒号按现有百分号编码。取值必须走现有拆分函数，不能按第一个冒号切开后直接用。
- `dst_tag_key` 在保存时规范化：去掉首尾空白，并把 `.` `/` `-` 换成 `_`。规范化后为空则拒绝。查找时用规范化后的 key 与拆分出的 tag key 比较。
- 指定 key 在目标 tag 中不存在、或对应值为空：本匹配对失败。
- 同一 key 出现多个值：任一值与源字段精确相等即本匹配对成功。
- 源字段为空（现口径，含空白字符串）则整条规则不命中。
- 精确比较：源字符串与取出的标签值直接 `==`，不做大小写折叠，不做包含。

### 对账与约束

- 含 `dst_tag_key` 的匹配对不能走「按目标字段精确值回查图」的加速路径（tag 列不是标量）。exact 标签匹配改为按编码后的 `key:value` 对目标 `tag` 做 `list_any[]` 成员回查，再在进程内按 key 取值做 AND。`iexact`/`contains` 或无法编码时仍读全量目标。
- 目标快照索引按「规范化 key 取出的值」建，避免每条源实例扫全量目标。
- 映射约束沿用关系上的 `mapping`。K8S 应用场景使用预置 `n:n`（一个应用可挂多个工作负载，一个工作负载也可挂多个应用）；`1:1` 下多目标仍按现口径记歧义并跳过。产品文案提示使用预置的 `application_run_k8s_workload`（n:n），不要改成 `1:1` 或 `1:n`。
- 自动边来源标记、禁用清边、启停全量回填、待重算队列不变。
- 旧规则没有 `dst_tag_key` 时解析为普通字段匹配，行为不变。

### 界面

- 自动关联弹窗：目标字段在源已选字符串字段时，允许选择类型为 `tag` 的字段。
- 预览里，目标为 tag 的每一对必须填写标签 key；未填不能保存。
- 源侧仍只列出当前已支持的非 tag 类型；tag 不能当源。
- 规则列表把 tag 匹配对显示成 `源字段 = 目标字段[key]`。
- 提示文案说明：多条件是 AND；K8S 建议至少应用标识 + 环境或集群；key 会按采集清洗规则保存；应用挂工作负载使用预置 n:n 关系，不要改成 1:1 或 1:n。

### 接口

- 创建/更新自动关联规则的请求体为匹配对增加可选 `dst_tag_key`。无该字段时与现网兼容。
- 列表/详情回传规范化后的 `dst_tag_key`。
- 不新增对外 OpenAPI 资源。

## Testing Decisions

好的测试只锁外部行为：校验接受/拒绝、序列化往返、给定源实例与目标 tag 算出的期望目标集合、加速路径不被误用、旧规则不含 tag key 时结果不变。不锁弹窗内部 state 形状，不锁图查询语句字面量（除非现有对账测试已经锁）。

- 规则校验与序列化：现有自动关联规则单测与中文 BDD 场景，补 tag 合法/非法/去重/规范化。
- 取值：用编码过冒号的 tag 样例，断言不能切错。
- 对账：现有 `_calculate_desired_target_ids` / `_matches_pair` 单测风格，补 AND 多 key、缺 key、空值、一应用多负载、`1:1` 歧义仍跳过。
- 目标快照：含 tag key 的规则不得按 tag 列对源标量做 IN；应走编码后的 `key:value` `list_any[]` 回查。
- 前端：抽匹配对展示与 tag key 规范化的纯函数做单测；弹窗提交 payload 带 `dst_tag_key`。

Prior art：`test_auto_relation_rule.py`、`test_auto_relation_rule_validate.py`、`auto_relation_rule.feature`、`test_auto_relation_reconcile_svc.py`、`test_auto_relation_targets.py`。

## Out of Scope

- 应用侧也打 CMDB 标签再两边按 key 对齐（方案 B）。
- 匹配对 OR、标签包含、忽略大小写、正则。
- 把关系画到 Pod；按 Pod 名或 ReplicaSet 名匹配。
- 预置自动关联规则或推荐标签 key 名单。
- 工作负载字符串字段 `labels`（原始 Label，非 tag 类型）。
- 候选确认箱、人工审批后再建边。
- 流量依赖、Admission 强制打标、按 Namespace 整仓挂应用。
- 服务树右侧改成工作负载列表、告警丰富专项改写。
- 新的对外 OpenAPI。

## Further Notes

- 落地后更新模型管理能力说明：标签类型在提供 `dst_tag_key` 时可以作为目标参与自动关联；源侧仍禁止标签。
- 产品记忆：应用对应稳定工作负载，标签只是 join key；默认教用户用 2～3 个 AND 条件。
- 本变更通用，云资源 tag、其它带标签模型同样可用，不写死 K8S key 名单。
- 回归证据（2026-12-09）：`server` 下 `uv run pytest apps/cmdb/tests/test_auto_relation_rule.py apps/cmdb/tests/test_auto_relation_rule_validate.py apps/cmdb/tests/bdd/test_auto_relation_rule_bdd.py apps/cmdb/tests/test_auto_relation_reconcile_svc.py apps/cmdb/tests/test_auto_relation_reconcile_regression_service.py -m "not django_db" --no-cov` → 139 passed, 6 deselected；`uv run pytest apps/cmdb/tests/test_auto_relation_pending.py -m "not django_db" --no-cov` → 12 deselected / 0 selected（全部 django_db）；`web` 下 `pnpm exec vitest run src/app/cmdb/utils/__tests__/autoAssociationTagMatch.test.ts` → 16 passed。
