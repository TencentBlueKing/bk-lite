# Vector 文件采集：多行合并不要写进 encoding

Status: implemented（2026-12-03）

## Problem Statement

文件日志打开多行合并后，Vector 0.48 在加载配置时失败，报错 `unknown field multiline, expected charset`，尚未读日志。缺陷单 SINC20261202000011（新安银行）已确认：下发配置把 `multiline` 放进了 `encoding`。正则和超时不是这次启动失败的原因。

## Facts

- 生成位置只有 `server/apps/log/support-files/plugins/Vector/file/file.child.toml.j2`。创建（`Controller.controller`）和更新（`CollectTypeService.update_instance_config_v2` → `render_config_template_content`）都渲染这份模板。节点上保存的是渲染结果，不是模板变量。
- 当前模板先打开 `[sources.file_<id>.encoding]`，再写 `multiline.*` 点号键。TOML 点号键属于当前已打开的表，所以解析结果是 `encoding.multiline`，`sources.file_<id>.multiline` 不存在。用该单的 `halt_before`、同一条时间戳正则和默认 `encoding_charset=utf-8` 渲染后已复现。
- 文件采集表单默认编码是 `utf-8`（`web/src/app/log/hooks/integration/collectors/vector/file.tsx`）。只要打开多行合并，就会写出 encoding 表。
- Vector 文件源的 `encoding` 只接受 `charset`。`multiline` 必须是源表下的同级表：`[sources.file_<id>.multiline]`，字段为 `condition_pattern`、`mode`、`start_pattern`、`timeout_ms`。
- 编辑回显走 `get_config_content` 解析后的 TOML，再由 `getVectorFileDefaultForm` 读取 `source.multiline`。错误配置回显时开关为关。用户不改开关直接保存，`getVectorFileParams` 不会提交 `multiline`，更新会把多行合并从配置里拿掉。
- Docker 模板 `docker.child.toml.j2` 的 `multiline.*` 仍写在 `[sources.docker_<id>]` 内，中间没有别的表头，不在本缺陷范围内。
- 已保存的错误内容不会因为部署新模板而改写。`update_child_config_content` 只在再次保存时更新库中的子配置。节点何时拉到新配置沿用现有 sidecar 同步。

## Solution

文件模板把多行合并写成独立表，和 `encoding` 平级。编辑回显若只在 `encoding.multiline` 里看到多行字段，仍按多行合并回填，使用户重新保存时走新模板，而不是把多行合并丢掉。

不批量改写已下发配置，不新增下发或重启通道。

## Implementation Decisions

只改这些文件：

| 文件 | 改动 |
|---|---|
| `server/apps/log/support-files/plugins/Vector/file/file.child.toml.j2` | 多行合并改为独立表 |
| `server/apps/log/tests/test_log_template_sandbox_rendering.py` | 渲染结果的解析契约 |
| `web/src/app/log/hooks/integration/collectors/vector/fileDefaults.ts` | 回显兼容 `encoding.multiline` |
| `web/scripts/log-vector-config-test.ts` | 回显与再保存的参数形状 |

不改 Docker 模板、表单文案、布局、创建接口的入参形状，也不做存量配置迁移。

### 模板

`{% if multiline %}` 块改为独立表，字段名不再带 `multiline.` 前缀。引号保持现状：正则用单引号，`mode` 用双引号，`timeout_ms` 为数字。表头和 `encoding` 谁先谁后都可以。

```toml
[sources.file_{{ component_suffix }}.multiline]
condition_pattern = '{{ multiline.condition_pattern }}'
mode = "{{ multiline.mode }}"
start_pattern = '{{ multiline.start_pattern }}'
timeout_ms = {{ multiline.timeout_ms }}
```

在该表上方留一行注释：点号键会落入当前已打开的表；多行合并必须是独立表，否则会进入 `encoding`，Vector 报 `unknown field multiline`。

不要把点号键挪到 `encoding` 表之前。那样当前解析能通过，但以后只要有人在中间插入表头就会复发。测试要同时锁定解析形状和独立表头。

### 回显

`getVectorFileDefaultForm` 选取多行来源：

1. `source.multiline.mode` 有值时用 `source.multiline`。
2. 否则用 `source.encoding.multiline`。
3. 两者都没有时，多行合并保持关闭，其余默认值不变。

`encoding.charset` 仍只从 `source.encoding.charset` 读取。正确形状和错误形状同时存在时，用正确形状。

### 测试

服务端用现有 `render_plugin_template`，`toml.loads` 后断言，不要只对原文做子串判断。三条：

1. 同时有 `encoding_charset=utf-8` 和多行合并。`mode=halt_before`，`condition_pattern` 与 `start_pattern` 都是 `^[0-9]{4}-[0-9]{2}-[0-9]{2}[ ][0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}[ \t]`，`timeout_ms=1000`。解析后 `source.multiline` 持有这四个字段，且反斜杠仍在；`source.encoding` 只有 `charset`。原文包含 `[sources.file_<小写后缀>.multiline]`。
2. 只有编码、没有 `multiline` 变量。解析后源上没有 `multiline`。
3. 只有多行合并、没有 `encoding_charset`。解析后 `source.multiline.mode` 存在，且没有 `encoding`。

前端在 `log-vector-config-test.ts` 增加：

1. 错误形状 `{ encoding: { charset: "utf-8", multiline: { mode, start_pattern, condition_pattern, timeout_ms } } }` 回显为多行合并开启，编码仍是 `utf-8`。再经 `getVectorFileParams` 后，`content.multiline` 为同级对象，`content.encoding_charset` 为 `utf-8`，`content` 上没有 `encoding`。
2. 同级 `multiline` 与 `encoding.multiline` 同时存在时，回显采用同级字段。

## 验收问题

实现会话必须逐条用本次运行的输出回答。不能回答的条目要写明命令和失败输出。

1. 三条服务端渲染用例是否都断言到了解析后的表位置，而不只是原文里出现 `multiline`？
2. 缺陷单那条正则在 `toml.loads` 之后是否仍包含 `\.` 和 `[ \t]`，没有被 TOML 吃掉反斜杠？
3. 独立表头是否被原文断言锁住，从而排除「把点号键挪到 encoding 前面」这种改法？
4. 错误形状回显后，不改字段再保存，提交给模板的 `content.multiline` 是否还在，且没有 `content.encoding`？
5. `git diff` 是否只触及上面四个代码文件和本 spec 的状态？Docker 模板是否没有改动？
6. 下面两条命令是否在本次实现后重新跑过，且退出码为 0？

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/log/tests/test_log_template_sandbox_rendering.py --no-cov
cd web && pnpm exec tsx scripts/log-vector-config-test.ts
```

不要求启动真实 Vector，也不要求浏览器点选。页面布局和文案没有改。

## 发布说明

部署新代码后，新创建的文件采集配置按正确层级渲染。已经下发、Vector 起不来的实例，需要在采集配置里打开并保存一次；回显会带出原来的多行规则，保存时按新模板重渲染。节点同步仍走原有 sidecar 路径。不写迁移脚本。
