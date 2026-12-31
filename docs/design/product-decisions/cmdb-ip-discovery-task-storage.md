# IP 发现任务存储产品决策记忆

- 最近更新：2026-12-22
- UUID 契约：[历史记录 cmdb-instance-uuid · FOLLOWUP_REMEDIATION_PLAN](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/cmdb-instance-uuid/FOLLOWUP_REMEDIATION_PLAN.md)

## 产品定位

IP 发现任务选择的是 CMDB 子网实例。创建页从已录入的 `subnet` 实例里勾选目标，和其它只选资产实例的采集插件是同一类操作。

## 已确认范围

- 创建页「选子网」读取 `model_id=subnet` 的实例，选项文案使用 `inst_name`。
- IP 发现任务继续把目标存成对象，不改成其它插件使用的实例快照数组。
- 立即采集进度页必须能打开 IP 发现任务，并显示采集目标。

## 已确认设计决策

- 存储保持 `{ subnet_uuids, scan_method, ports }`，`input_method=2`。
- `scan_method` 和 `ports` 继续放在这份对象里。
- 采集器按对象读取 `subnet_uuids`，再查子网计算 CIDR。
- 序列化只接受 `subnet_uuids`，不接受 `subnet_ids`。
- 进度页按现有对象读取目标。打开进度页不要求先改创建、保存和下发契约。
- 其它插件继续保存实例快照数组，字段包含 `inst_uuid`、`inst_name`。

## 明确后置

- 把 IP 发现改成和其它插件同一种实例数组存储。
- 把 `scan_method`、`ports` 迁到 `params`。
- 同步修改序列化校验、节点下发、子网参数提取、按资产反查任务，以及存量任务迁移。
- 存储统一前，如果进度页要显示子网实例名，按已保存的 `subnet_uuids` 再查子网实例。

## 仍待确认

无。

## 已替代决策

无。
