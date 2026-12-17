# Packetbeat Windows 网卡在节点渲染时统一决定

状态：ready

## 问题

Issue #7441：从「日志集成 → 网络流量 (Packetbeat) → 接入」给 Windows 节点建配置，网卡被写成
`any`，Packetbeat 启动即退出：`Exiting: any interface is not supported on windows`。

#7351 已把节点默认值改成按系统取值（`Sidecar.default_packetbeat_device`：Windows →
`default_route`，其他 → `any`）。但日志模块在保存时自己又算了一次网卡：

- 前端 `flows.tsx` 写死 `DEFAULT_DEVICE = 'any'`，没填也提交 `any`。
- 服务端 `plugin_controller.build_child_env_config` 与 `collect_type.update_instance_config_v2`
  用 `or "any"` 兜底，再按系统归一化后写进子配置 `PACKETBEAT_DEVICE`。

最终配置由 `Sidecar.get_node_config` 渲染：先取 `get_variables(node)`（节点默认值），再被子配置
`collect_child_render_variables` 覆盖。日志模块写入的 `any` 覆盖了节点默认值。根因是网卡怎么选
分散在三处（前端、日志服务端、节点管理）。

## 决定

最终网卡只在节点管理渲染配置时按节点系统决定一次；日志模块与前端只保存用户原样填写的值。

### 数据形状

- 子配置 env `PACKETBEAT_DEVICE_INPUT`：用户原样输入（去首尾空格），可为空字符串，用于编辑回填。
- 子配置 env `PACKETBEAT_DEVICE`：同上的原样输入，**始终写入**（没填写空字符串）。子配置 env
  更新是整体替换（`NatsService._merge_and_encrypt_env_config` 只保留新传入的键），显式写空字符串
  保证清空时不残留旧值。
- 渲染时 `PACKETBEAT_DEVICE` 的最终值 = `Sidecar.resolve_packetbeat_device(原值, node.operating_system)`。

### 解析规则 `Sidecar.resolve_packetbeat_device(device, operating_system) -> str`

按逗号拆分、去空白、丢弃空项：

| 节点系统 | 输入 | 结果 |
|---|---|---|
| windows | 空 / None | `default_route` |
| windows | 含 `any`（大小写、首尾空格不敏感） | 丢弃 `any` 项；剩余为空 → `default_route` |
| windows | 多个 | 取第一个（沿用现状） |
| windows | 单个（索引、`default_route`、`\Device\NPF_{GUID}`、网卡名） | 原样 |
| 其他 | 空 / None | `any` |
| 其他 | 多个 | `any`（沿用现状） |
| 其他 | 单个（含 `any`） | 原样 |

系统判断用 `NodeConstants.WINDOWS_OS`，比较前转小写。空值默认复用现有 `default_packetbeat_device`。

### 改动范围

1. `server/apps/node_mgmt/services/sidecar.py`
   - 新增 `resolve_packetbeat_device`（静态方法，紧挨 `default_packetbeat_device`）。
   - `get_node_config`：`variables.update(child_render_variables)` 之后、渲染之前，
     `variables["PACKETBEAT_DEVICE"] = Sidecar.resolve_packetbeat_device(variables.get("PACKETBEAT_DEVICE"), node.operating_system)`。
   - `get_variables`、`get_node_config_env`、ETag 缓存逻辑不改。
2. `server/apps/log/utils/plugin_controller.py`
   - `build_child_env_config`：Packetbeat flows 分支只写
     `PACKETBEAT_DEVICE_INPUT = PACKETBEAT_DEVICE = str(device or "").strip()`，不再查系统、不再归一化。
   - 删除 `default_packetbeat_device`、`normalize_packetbeat_device`（确认无其他调用方）。
   - `controller()` 调 `build_child_env_config` 时不再需要注入 `operating_system`；`node_os_map`
     仍用于模板渲染，保留。
3. `server/apps/log/services/collect_type.py` `update_instance_config_v2`
   - Packetbeat flows 分支：`child_content` 含 `device` 键时用它（含空字符串）；不含时回退到现有
     `child_env` 的 `PACKETBEAT_DEVICE_INPUT`，再回退 `PACKETBEAT_DEVICE`；去空格后写入两个键。
   - 删除为归一化而做的 `NodeMgmt().get_nodes_by_ids` 查询与 `or "any"`。
4. `web/src/app/log/hooks/integration/collectors/packetbeat/flows.tsx`
   - 删除 `DEFAULT_DEVICE`；新建默认值 `''`；创建、编辑提交都用 `(device || '').trim()`。
   - 编辑回填：`child.env_config.PACKETBEAT_DEVICE_INPUT ?? child.env_config.PACKETBEAT_DEVICE ?? base 同序 ?? ''`。
5. `web/src/app/log/hooks/integration/common/flowsPacketbeatFormItems.tsx` 与
   `web/src/app/log/locales/{zh,en}.json`
   - placeholder 改为新 key `log.integration.packetbeatDevicePlaceholder`：「留空按节点系统自动选择」。
   - `packetbeatDeviceHint` 改写为：留空时 Windows 使用默认路由所在网卡、Linux 使用 any；Windows
     不支持 any，填写 any 也按默认路由所在网卡；Linux 填多个网卡按 any 采集全部网卡，Windows 填多个
     只使用第一个。

不做：前端按节点系统动态切换 placeholder（一次接入可选多台不同系统的节点）；保存时拒绝 `any`；
数据迁移脚本；改 Packetbeat.json 模板。

## 存量与发布

- 已下发 `PACKETBEAT_DEVICE=any` 的 Windows 配置无需重新保存：渲染时被解析为 `default_route`。
  配置 ETag 缓存 5 分钟过期（`ControllerConstants.E_CACHE_TIMEOUT`），sidecar 下次带 ETag 拉取
  渲染接口时拿到新配置。
- 会改变已有 Windows 节点实际收到的配置（从启动失败变为可运行），属于「对主机的动作」，PR 标
  `review:human`。
- 回滚：`git revert`，无数据变更。

## 验收

1. 解析规则表逐行有 `_pure` 单测（`server/apps/node_mgmt/tests/test_sidecar_packetbeat_device.py`）。
2. `get_node_config` 渲染测试（DB）：Windows 节点 + 子配置 env `PACKETBEAT_DEVICE=any` → 渲染结果含
   `packetbeat.interfaces.device: "default_route"`；Windows 节点子配置 env 为空字符串 → `default_route`；
   Linux 节点 `eth0,eth1` → `any`；Linux 节点 `eth0` → `eth0`。
3. 日志模块：创建路径空值 → 两个键都是 `""`；`eth0,eth1` 原样保存；更新路径 `device: ""` 覆盖旧值、
   不调用 `get_nodes_by_ids`；`content` 不含 `device` 时保留旧输入。
4. 门禁：`server` 相关测试与 flake8/black/isort 通过；`web` 的 `pnpm lint`、`pnpm type-check` 通过。
5. 本机真实环境：Windows 节点记录 + 存量 `any` 子配置，调用
   `GET /node/sidecar/configurations/render/{node_id}/{configuration_id}`，返回模板中网卡为 `default_route`。
