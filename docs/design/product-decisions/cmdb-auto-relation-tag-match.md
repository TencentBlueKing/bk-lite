# CMDB 自动关联标签匹配产品决策记忆

- 最近更新：2026-12-09
- 当前规格：`specs/changes/cmdb-auto-relation-tag-match/spec.md`

## 产品定位

标签匹配是模型自动关联的一种取值方式，不是新的关系类型，也不是 K8S 专用映射器。应用仍是业务身份；K8S 上对应稳定工作负载；标签只负责对上号。

## 已确认范围

- 方案 A：应用（或其它源模型）用普通字符串字段，去对目标实例 `tag` 里指定 key 的值。
- 一条规则多匹配对，全部满足才建边（AND）。
- 挂在已有模型关系上。官方种子预置 `应用 --run--> k8s_workload`（`application_run_k8s_workload`），映射 `n:n`。
- Pod 不写这条自动边，沿 `pod group workload` 继承。

## 已确认设计决策

- 扩展现有自动关联，不另做 K8S 插件式关联。
- 匹配对增加 `dst_tag_key`；源禁止 tag（方案 B 后置）。
- 前端一条 dest tag 可对应多条源字符串字段（各自填 key），以支持应用名+环境同时对同一 tag 字段。
- 保存时把 `.` `/` `-` 换成 `_`，对齐 kube-state-metrics 写入 CMDB 的 key。
- 缺 key、空值、源字段空 = 不命中。
- 默认教 2～3 个 AND 条件（应用标识 + 环境或集群），避免只对一个同名标签。
- 预置 `application_run_k8s_workload`（n:n、快捷筛选开），不预置推荐标签 key 名单。

## 明确后置

- 方案 B：应用自己打 CMDB 标签再两边对齐。
- 标签包含、忽略大小写、OR、候选审批箱。
- 服务树右侧以工作负载为主成员。
- 流量依赖成图。

## 仍待确认

无。

## 已替代决策

- 2026-12-09：原先「应用直接对应 Pod 标签」改为对应工作负载，标签只作 join key。
- 2026-12-09：原先不预置 `application_run_k8s_workload`，改为官方模型种子预置 `run` n:n。原因：没有这条关系就无法配自动关联。

## 决策来源

- 用户确认方案 A（应用普通字段对目标 tag key）。
- `specs/changes/cmdb-auto-relation-tag-match/spec.md`
