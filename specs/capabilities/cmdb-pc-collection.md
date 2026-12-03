# CMDB PC 配置采集

## 能力边界

- 支持通过 WinRM 采集 Windows PC，通过 SSH 采集 macOS PC。
- 一个采集任务只配置一种操作系统。
- 一台 PC 只由一个任务采集，任务范围由用户负责避免重叠。
- 不支持删除原任务后，由新任务重新接管同一台已保留的 PC。
- 手工执行同步 VictoriaMetrics 中该任务最新上报的结果，不保证立即发起远程采集。
- 删除采集任务不级联删除图中的 PC、软件及其关联。

## 数据与身份

- PostgreSQL 复用 `CollectModels`，不建立 PC 权威归属或任务移交表。
- PC 使用规范化硬件 UUID 标识；UUID 无效时回退到设备序列号。
- 软件实例 ID 由 PC 身份和稳定软件 key 派生。
- 图中使用 `pc`、`pc_software`，软件通过 `install_on` 关联到 PC。
- `collect_task` 只记录资产创建来源，不承担并发控制或任务接管语义。
- 自动采集只更新白名单字段，人工维护的资产字段不得被覆盖。

## 快照与对账

- 每台 PC 独立形成快照并独立对账，单台失败不阻断其他目标。
- `complete` 快照且全部软件写入、关联成功后，才允许删除当前 PC 缺失的软件。
- `partial` 快照允许更新，不允许删除，并使任务进入部分成功状态。
- 立即清理和过期清理都只处理当前 PC 的 `install_on` 软件，永不删除 PC。
- 新建软件若关联失败，必须补偿删除本轮创建的孤立软件实体。
- 未查询到任何 PC 快照时任务失败，并提示检查目标采集及数据上报时间。

## 执行安全

- Stargazer 只允许 PC 插件目录内四个内置发现/身份脚本。
- Windows 和 macOS 的实际执行路径都必须在进入远程执行器前完成白名单解析。
- 凭据只通过环境或执行请求安全传递，日志与错误结果不得回显密码、私钥或密码短语。
- 两种操作系统都采集 CPU、内存、磁盘；Windows 始终采集 BIOS 序列号。

## 验证接缝

- `PCInventoryCollector`：脚本边界、身份、输出限制及错误脱敏。
- `parse_pc_vm_rows`：快照归组、最新轮次及完整性降级。
- `PCSnapshotReconciler`：字段白名单、关联、补偿和限定范围删除。
- PC 任务状态聚合：失败、混合、部分成功与完整空快照。
- `model_config.xlsx`：PC 软件字段与 `install_on` 关系。
- Web 合同：同步语义、通用横向表单布局和插件说明入口。

实现链路与图模型示意见 `server/apps/cmdb/docs/notes/pc-collection-architecture.md`。
