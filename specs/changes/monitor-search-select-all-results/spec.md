# 指标搜索批量选择：全选当前页与全选搜索结果

Status: implemented

对应需求 p398_1230。前置变更：`specs/changes/monitor-search-asset-batch-select/spec.md`（已实现，本变更不改它）。

## Problem Statement

一线人员在指标搜索「批量选择资产」弹框里只能逐个点选，客户要求一键选择一批实例。直接全选当前对象的全部实例不合理：每个实例展开成曲线，范围查询有序列预算，实例 ID 会拼进 PromQL。

实测（本地 VictoriaMetrics v1.106.1，默认配置）还发现：单条 PromQL 超过 `-search.maxQueryLen=16384` 字节会被拒绝。单键实例（主机）拼成一段正则，约 950 台失败；复合键实例（Pod）每个实例复制一份模板再用 `or` 连接，约 125 个就失败。VictoriaMetrics 的 422 在 `VictoriaMetricsAPI._do_request` 里 `raise_for_status` 抛出，接口变成笼统 500。所以今天手动勾上百个 Pod 已经查不出来，前端只按序列数拦截全选也不成立。

## Solution

两部分一起交付：

1. 服务端 `query_by_metric_range` 在查询超长时按实例分块查询再合并，使实例数真正受序列预算约束，而不是受查询长度约束。
2. 前端弹框：表头只选当前页；有关键词且命中跨页时，选满本页后可再全选全部命中；全选后的已选总数超过 2000 时不提供全选，并说明原因。

## User Stories

1. As a 一线运维, I want 表头复选框只勾当前页, so that 我不会无意选中看不见的实例。
2. As a 一线运维, I want 输入关键词后一次全选所有命中, so that 不用逐页点。
3. As a 一线运维, I want 取消这批命中时只去掉命中项, so that 之前另外勾的实例还在。
4. As a 一线运维, I want 选得太多时先被告知并要求缩小关键词, so that 不会点了搜索才失败。
5. As a 一线运维, I want 选几百个 Pod 也能画出曲线, so that 全选的结果确实可用。

## Implementation Decisions

### 服务端：超长查询分块

- 改动入口是 `AuthorizedMetricQueryService.query_range`（`server/apps/monitor/services/authorized_metric_query.py`），即 `POST /monitor/api/metrics_instance/query_by_metric_range/`。`prepare()`、`query_instant()` 和其他调用方不改。
- 字节预算：渲染后的单条查询（含 `get_metrics_range` 外层加的 `limitk(N+1, ...)`）必须低于 16384 字节。在 `metric_query_contract.py` 定义一个常量，留出余量（参考 `network_device_resource_top.py` 的 `QUERY_BYTE_BUDGET = 16128`，它不是从 VM 读取的协议字段）。
- 未超预算时，生成的查询必须与现在逐字相同，走原来的单次 `Metrics.get_metrics_range`。现有测试不得为此修改断言。
- 超预算时，把已授权的 `instance_ids` 按顺序贪心切块，每块用现有 `_build_query` 规则渲染（单键正则 / 复合键 `or`，维度筛选、`isolate_metric_query`、汇聚包装都不变），保证每块查询在预算内。单个实例自身就超预算时，抛 `AuthorizedMetricQueryError`（走现有 `ValidationAppException` 映射），不发 VM 请求。
- 合并语义：所有汇聚方式都按实例标识（AVG 再加已声明维度）分组，按实例切块后各块序列不重叠，结果列表直接拼接。
- 预算语义保持现状且以合并结果为准：时长与单序列点数在发请求前检查一次；每块加 `limitk(series_limit + 1, ...)`；合并后用 `Metrics._enforce_range_response_budget` 检查序列数和总点数，超了抛现有 `MetricsQueryBudgetExceeded`（视图已映射为 422 和「指标范围查询超过服务端预算……」，前端会弹出这条消息）。
- `card_budget=True` 时：每块按现有卡片规则加 limitk，合并后再走 `finalize_card_series_budget` 截断与标注。
- 断点检测（`detect_gaps`）与补点（`fill_missing`）作用于合并后的结果；需要按采集间隔二次查询时，同样按块查询再合并。
- 推荐实现：让 `Metrics.get_metrics_range` 接受一组查询（单条时行为不变），把「向 VM 取数」收敛成一处循环，其余预算、检测、补点逻辑只跑一次。不要复制一份 `get_metrics_range`。
- 块之间串行请求即可，不新增并发池。任一块 VM 失败时整体失败，不返回部分结果。
- 日志遵守 `specs/capabilities/backend-engineering.md` §8：不新增 INFO；如需记录分块，只在 DEBUG 记有界汇总（块数、实例数），不记查询正文或实例 ID。

### 前端：批量选择弹框

文件：`web/src/app/monitor/(pages)/search/instanceBatchSelectModal.tsx`、`searchQueryLogic.ts`、`queryPanel.tsx`，以及 `web/src/app/monitor/locales/{zh,en}.json`。

- 数据形状不变：草稿仍是 `draftIds: string[]`。新增状态只允许是现有的 `keyword / page / pageSize / draftIds`；提示条内容由它们派生，不另存「是否已全选」。
- 在 `searchQueryLogic.ts` 增加纯函数：
  - 并入命中：保持已有顺序，新 id 按筛选结果顺序追加，去重；未命中的已选保留。
  - 去掉命中：只删除命中集里的 id。
- 常量 `SEARCH_INSTANCE_SELECTION_LIMIT = 2000`，与服务端 `RANGE_QUERY_MAX_SERIES` 默认值对齐。服务端仍是最终裁决者。
- 表头复选框维持现状：只勾 / 取消当前页，其他页已勾的保持不动。每页最多 100 条（现有 `PAGE_SIZE_OPTIONS`）。
- 提示条显示条件：`keyword.trim()` 非空，且 命中数 > 当前页行数，且 当前页每行都已选中。三种内容：
  - 命中未全选、并入后总数 ≤ 2000：「已选择本页 N 个。全选全部 M 个搜索结果」（后半句是按钮）。
  - 命中未全选、并入后总数 > 2000：「命中 M 个，全选后共 K 个，超过单次查询上限 2000，请缩小关键词」，不显示全选按钮，草稿不变。
  - 命中已全部在草稿里：「已选择全部 M 个搜索结果。取消选择这些结果」（后半句是按钮，只去掉命中，不关弹框）。
- 关键词为空时永远不出现提示条，也没有任何「全选全部实例」入口。
- 已选总数沿用 `CustomTable` 分页栏的「已选 N 项」，它在开启行选择时一直显示，不再另加计数。
- 不按对象类型分支；主机、Pod 等同一套逻辑。
- 确定：用草稿替换当前查询组 `instanceIds`；取消：不改。翻页、勾选、全选、取消全选都不清空关键词。
- 布局用 Tailwind，颜色用 `var(--color-*)`，提示条优先用 AntD 现有组件；不新建 SCSS Module。
- 文案进 i18n，中英文都补。

### 前端：条件值下拉限量

- `queryPanel.tsx` 的 `loadConditionValueOptions` 现在对该组每个已选实例各发一次 `getMetricsInstanceQuery`（并发 4）。全选后会变成上千个请求。改为只取前 20 个已选实例收集可选值，常量命名清楚；缓存键规则不变。

## Testing Decisions

服务端（`server/apps/monitor/tests/`，sqlite 运行）：

- 未超长：查询文本与现状一致，VM 只调用一次。
- 单键超长（如 1200 个主机 ID）、复合键超长（如 300 个 Pod）：VM 被调用多次，每条查询（含 limitk）字节数 < 16384，所有实例都恰好出现在某一块里，合并结果包含所有块的序列。
- 合并后序列数超预算时抛 `MetricsQueryBudgetExceeded`，reason 为 `series`。
- `detect_gaps` 在分块路径下覆盖所有块的序列。
- 单个实例自身超长时报错且不访问 VM。
- 某块 VM 失败时整体失败。

前端（vitest，沿用 `queryPanel.batchSelect.test.tsx` 的 mock 方式）：

- 纯函数：并入保序去重并保留未命中已选；去掉只删命中。
- 无关键词：表头只选当前页，无提示条、无全选入口。
- 关键词跨页，且事先勾过一条未命中实例：选满本页后出现提示；点全选后跨页命中都被勾上，那条未命中仍在，关键词仍在。
- 命中全选后提示变成「已选择全部」；点取消只去掉命中。
- 并入后总数 > 2000：显示超限说明、无全选按钮，草稿不变。
- 主机形态（单段 ID）和 Pod 形态（身份路径）两组数据行为一致。
- 确定只替换当前组；底部取消不写回。
- 条件值下拉：已选 25 个实例时最多发 20 个请求。

## Out of Scope

- 资产下拉里加「全选全部实例」。
- 不选资产时查询全部实例。
- 全量合成一个汇总值。
- 按维度基数预估序列数（维度展开超预算由服务端返回明确提示）。
- 调整 VictoriaMetrics `-search.maxQueryLen` 或序列预算默认值。
- `prepare()` / 即时查询 / NATS 查询路径的分块。

## 验证

本地 `.env` 的 `INSTALL_APPS` 不含 `cmdb`，而 `monitor` 启动会导入 CMDB 模型。下面的服务端命令在规定变量之外加了 `INSTALL_APPS=system_mgmt,console_mgmt,node_mgmt,monitor,log,apm,alerts,rum,cmdb`，否则 Django 起不来。并加了 `--override-ini='addopts='`，避免 `pytest.ini` 把 HTML 报告写进工作区。`--no-cov` 仍在。

服务端（204 passed，0 failed，65.17s）：

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true \
  INSTALL_APPS=system_mgmt,console_mgmt,node_mgmt,monitor,log,apm,alerts,rum,cmdb \
  uv run pytest \
  apps/monitor/tests/test_authorized_metric_query_range_chunks.py \
  apps/monitor/tests/test_metrics_gap_detection.py \
  apps/monitor/tests/test_authorized_metric_query_view.py \
  apps/monitor/tests/test_authorized_metric_query_service.py \
  apps/monitor/tests/test_nats_monitor_handlers.py \
  apps/monitor/tests/test_dashboard_query_capabilities.py \
  apps/monitor/tests/test_generic_query.py \
  apps/monitor/tests/test_openapi_gateway.py \
  --no-cov -q --override-ini='addopts='
```

前端：`cd web && pnpm exec vitest run 'src/app/monitor/(pages)/search'`，7 files，44 passed。接着 `pnpm type-check` 与对改动 ts/tsx 的 `pnpm exec eslint`，退出码都是 0。

本地 VictoriaMetrics（`127.0.0.1:8428`，`/health` 200）：300 个复合键 Pod 的整段查询（含 `limitk`）26733 字节，返回 422；按本实现切成 2 块，16053 与 10713 字节，两块都返回 200。

本地页面（`http://127.0.0.1:3000/monitor/search`，临时灌入 3032 台主机后已删除）：无关键词时表头只选中当前页 20 条，第二页未选，没有全选入口。关键词 `web` 命中 30 条，选满本页后出现「全选全部 30 个搜索结果」，确认后跨页命中被勾上，已选从 40 变为 50（页外原有 20 条还在）；「取消选择这些结果」后回到 20，关键词仍在。关键词 `batch` 命中 2001 条且本页已选满时，只显示「命中 2001 个，全选后共 2001 个，超过单次查询上限 2000，请缩小关键词」，没有全选按钮，已选仍是 20。关键词 `chunk` 全选 1000 条并确认后，资产显示 `batch-0 + 1019 ...`。选 CPU 使用率后搜索，`query_by_metric_range` 返回 200，用时约 464 毫秒，结果卡正常渲染（模拟实例没有 CPU 采样，显示这个时间范围内没有采样点）。
