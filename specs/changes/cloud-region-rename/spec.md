# 云区域显示名可改，运行身份冻结

Status: done

需求来源：p398_1129。直连云区域当前不能改名；直接改 `CloudRegion.name` 会打断探活、采集路由和启动初始化。本变更把运行身份和显示名拆开，使默认区域和自定义区域都可以改显示名。

## Problem Statement

节点管理里的云区域名称同时承担两件事：给人看的显示名，以及 NATS 实例 ID、部署 `ZONE_NAME`、Stargazer 命名空间用的运行身份。默认云区域 `id=1` 的名称固定为 `default`，页面不允许编辑。客户需要把直连区域改成自己的显示名，例如「腾讯团体云」。如果只改存储名称，健康检查会去找 `{新名称}` / `{新名称}_stargazer`，采集会路由到不存在的实例，`batch_init` 还会把名称写回 `default`。

## Solution

每个云区域增加不可变字段 `zone_name`。创建时 `zone_name` 等于当时的名称；之后改名只改 `name`。默认区域的 `zone_name` 保持 `default`。探活、部署和采集路由使用 `zone_name`。页面、OpenAPI 和 CMDB 下拉继续展示 `name`。默认区域允许改名称和介绍，仍然不能删除，也不能改代理地址或走代理生命周期。启动初始化只在首次创建默认区域时写入默认名称和介绍，之后不再覆盖用户改过的值。

## User Stories

1. As a 节点管理员, I want 编辑默认云区域的名称和介绍, so that 直连区域可以显示成客户自己的名称。
2. As a 节点管理员, I want 改名后默认区域仍显示为内置且不能删除, so that 平台托管边界不因改名消失。
3. As a 节点管理员, I want 改名后默认区域的 Stargazer 和 NATS Executor 仍按原来的实例身份探活, so that 页面健康状态不会因为改名变红。
4. As a 采集任务, I want 按云区域 ID 解析到冻结的 `zone_name`, so that 改显示名后仍打到原来的 `{zone_name}_stargazer`。
5. As a 自定义云区域管理员, I want 部署后再改显示名也不改变该区域的运行身份, so that 已部署的代理实例不用重装。
6. As a 平台启动流程, I want 再次执行初始化时保留已改过的默认区域名称和介绍, so that 重启不会把显示名写回 `default`。
7. As a CMDB 或监控用户, I want 云区域下拉和列表显示改名后的名称, so that 我看到的是当前显示名，而不是内部运行身份。

## Implementation Decisions

- `CloudRegion.zone_name` 唯一、创建后不变。存量行回填 `zone_name = 当前 name`。模型保存时若 `zone_name` 为空，则写成当时的 `name`。更新接口不接受修改 `zone_name`。
- `CloudRegion.name` 继续全局唯一，作为可编辑显示名。OpenAPI 的 `name` 仍是显示名。RPC `cloud_region_list` 同时返回 `name` 和 `zone_name`。
- `is_default` 只认 `id == 1`，不再用 `name == "default"`。改名后的默认区域仍受保护；其他区域即使名叫 `default` 也不因此变成默认区域。
- 默认区域更新只允许 `name` 和 `introduction`。代理地址变更、代理暂存/激活/取消、删除、部署脚本仍拒绝。自定义区域原有编辑能力保持，改名同样不改 `zone_name`。
- 健康检查、区域级 `nats-executor` / `stargazer` 实例 ID、代理部署载荷里的 `zone_name` 使用 `CloudRegion.zone_name`。不要求改容器 `NATS_INSTANCE_ID`，也不要求重部署默认区域的 stargazer / nats-executor。
- 采集路由优先按云区域 ID 取 `zone_name`；RPC 行没有 `zone_name` 时回退 `name`。历史快照里的 `cloud_name` 等于当时的名称，回填后等于 `zone_name`，因此旧任务仍可按存量 `cloud_name` 路由。新写入的接入点 `cloud_name` 继续存 `zone_name`，避免把显示名写进路由键。
- 主机实例名、CMDB 下拉、节点列表标题使用显示名。本次不回写已经落库的主机实例名。
- 列表多语言仍按存储名取 `cloud_region.{name}.name`。未改名的默认区域继续显示「直连区域」/ `Direct Connection Zone`。改名后语言包未命中，显示存储的新名称。编辑表单提交存储名，不提交多语言覆盖后的显示名。
- `cloud_init` 对默认区域改为首次创建；已存在时只补空的 `zone_name`，不覆盖名称和介绍。默认区域环境变量同步保持现状。
- 默认区域改名后，再新建一个显示名为 `default` 的区域会与默认区域的 `zone_name` 冲突，创建失败。这是运行身份唯一约束的结果。

## Testing Decisions

只断言外部能观察到的行为：接口返回、库里的 `name` / `zone_name` / `is_default`、探活和采集实际使用的实例 ID、初始化后的名称是否被覆盖。

- 默认区域可以通过更新接口改名称和介绍；改名后 `is_default` 仍为真，`zone_name` 仍为 `default`，删除和代理生命周期仍被拒绝。
- 自定义区域改名后 `zone_name` 保持创建时的值。
- `cloud_init` 连续执行两次不覆盖已改名称；环境变量同步仍生效。
- 默认区域改名后，健康检查实例 ID 仍是 `default` 和 `default_stargazer`。
- `cloud_region_list` 返回显示名和 `zone_name`。CMDB / 监控按云区域 ID 解析 Stargazer 命名空间时使用 `zone_name`。
- 默认区域改名后，再创建 `name=default` 的区域因 `zone_name` 冲突失败。
- 节点管理页面：默认区域卡片有编辑、无删除；编辑框可改名称和介绍，代理地址只读；列表显示新名称。自定义区域仍可编辑。

前序测试是现有的默认区域不可删、代理生命周期拒绝、`cloud_init` 幂等、区域级实例 ID 契约，以及 CMDB `cloud_region_list` 名称映射。

## Out of Scope

- 把默认区域改成某个客户专用固定文案，或只做显示层替换而不开放改名。
- 重写历史主机实例名，例如把已有的 `IP[default]` 批量改成新显示名。
- 修改默认区域容器的 `NATS_INSTANCE_ID`，或要求重新部署默认 Stargazer / NATS Executor。
- 告警通知里云区域显示成数字的问题（p398_1079），与本次分开。
- 允许删除默认区域，或允许修改默认区域的代理地址。
