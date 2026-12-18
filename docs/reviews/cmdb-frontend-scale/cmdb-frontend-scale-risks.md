# CMDB 前端规模风险记录

- 记录日期：2026-11-06
- 状态：未实施。本文只记录扫描结论和修改方案，供后续讨论，不作为当前提交的一部分。
- 范围：模型、资产、关联、任务数量上升后，前端的时间、内存和并发。低风险项不在本文展开。
- 已完成、不在本文实施：自动关联规则和资产关联列表的模型属性批量查询与页面间缓存，提交 `e85455775e`。

低风险、本次不改：

- 采集任务状态和概览的 30 秒轮询。请求次数固定，不随资产数量放大。
- K8s Pod 筛选选项。请求次数固定，约 8 次，单次 `pageSize` 500。

建议以后的实施顺序：扫描命中抽屉、`page_size: 10000` 下拉；用户列表、配置文件版本；高级筛选缓存；关联列表分页、应用拓扑上限。

## 1. 资产关联关系列表

风险：高。

现状：

- 列表走 `instance_association_instance_list_by_uuid`（`server/apps/cmdb/services/instance.py`）。一次返回该实例的全部分组，每个分组带完整 `inst_list`。
- 边属性上没有 `model_id` 时，会退回扫描全部实例关联边，再在内存里按端点过滤。
- 前端 `web/src/app/cmdb/(pages)/assetData/detail/relationships/list.tsx` 默认展开所有有实例的分组。属性已按目标模型去重并走批量接口，但实例行仍然一次到齐。
- 同一接口还被服务树、OpenAPI、NATS、`selectInstance.tsx`、`PortLinkModal.tsx` 使用。不能改默认返回形状。

方案：

- 保留现有列表接口的默认语义。
- 增加 `summary=1`：只返回分组头和 `inst_count`，不带 `inst_list`。
- 增加 `model_asst_id` + `page` + `page_size`：只查一个分组的一页，`page_size` 最大 50。带 `model_asst_id` 的查询禁止退回全图扫描。
- 列表页先拉 summary。只展开第一个非空分组，或从菜单点进来的那一组。每页 20 条。同时最多 4 个分组分页请求。属性批量查询只覆盖已展开分组的目标模型。收起分组时丢掉行，保留计数。
- `selectInstance` 改为只要 `{model_asst_id, src_inst_uuid, dst_inst_uuid}`，不要完整实例。
- `PortLinkModal` 只查接口类关联。

## 2. 扫描命中抽屉

风险：高。

现状：

- 服务端 `ScanHitPagination.max_page_size = 200`（`server/apps/cmdb/serializers/scan_serializer.py`）。
- 前端 `ScanHitsDrawer.tsx` 的 `fetchAllHits` 按 `HIT_FETCH_SIZE = 200` 把全部命中拉完。执行未结束时，每 5 秒再整包重拉。
- 匹配、未匹配、置信度、家族筛选都在浏览器里做。批量操作提交已选 `hit_ids`。

方案：

- 新增 `GET .../executions/{id}/hits/summary`：已匹配 / 未匹配数量，以及按 `family_run.model_id` 的数量。
- 现有分页命中接口增加 `matched=1|0`、`confidence`（可多值）、`model_id`。单页仍最大 200。
- 抽屉只请求当前标签、当前家族、当前置信度的一页。
- 每 5 秒只轮询已有的执行详情。`received_count` 或状态变化时，再刷新 summary 和当前页。执行结束后停止轮询。
- 跨页勾选保留在 `Set` 里。现有批量接口继续收 `hit_ids`。不做「先拉全量再全选」。
- 以后可选：批量接口直接接受同一套筛选条件。

## 3. page_size 10000 的下拉

风险：高。

现状：这些下拉一次拉目录：

- `baseTask.tsx`：`fetchOptions` 和 `getCollectNodes`，`page_size: 10000`。
- `ipTask.tsx`：子网 `page_size: 10000`。
- `ScanTaskDrawer.tsx`、`featureLibrary/collectionTool/page.tsx`：采集节点 `page_size: 10000`。

方案：

- 改为远程搜索，`page_size: 20`，输入防抖 300ms，已选项保持可见。
- `baseTask` 的实例选项按 `inst_name` contains 搜索。禁用状态仍只根据 `getCollectModelInstances` 返回的 id 判断。
- 子网按名称搜索。
- 采集节点按名称加分页。若服务端还没有 `node_type` 参数，补上后再在服务端过滤 `container`。编辑表单用详情里的当前节点回填，不缓存整本目录。

## 4. CMDB 用户列表

风险：中。

现状：

- `search_user_list`（`server/apps/system_mgmt/viewset/user_viewset.py`）支持 `search`、`page`、`page_size`，默认 10，服务端没有上限。
- CMDB `web/src/app/cmdb/context/common.tsx` 进入页面就请求 `page_size: 10000`，供表格 `renderUserDisplay`、筛选和操作日志的操作人选择使用。
- 告警页也在请求 10000。不能先给这个接口加全局上限。

方案：

- CMDB 停止预拉 10000。
- `search_user_list` 增加可选 `ids`，最多 100 个，返回 `id`、`username`、`display_name`。当前页按 id 做小缓存，给 `renderUserDisplay` 用。
- 操作日志和高级筛选里的用户选择改为远程搜索，`page_size: 20`。
- 告警迁走之前，不要全局封顶 `page_size`。

## 5. 高级筛选二跳

风险：中。

现状：

- `advancedFilterDrawer.tsx` 的 `useModelEdges` 在抽屉打开，或已有条件时，先拉当前模型的全部关联，再对每个相邻模型各拉一次关联。相邻模型越多，并发越高，而且每次打开都重拉。

方案：

- 按模型 id 缓存关联，进行中的请求合并。关联创建或删除时，失效两端模型的缓存。
- 打开抽屉时不请求。用户添加一条关联条件时，才拉当前模型的关联。选定第一跳之后，只拉那一个目标模型。

## 6. 配置文件版本

风险：中。

现状：

- `CustomPageNumberPagination` 遇到 `page_size` 为 `None`、`0` 或 `-1` 时关闭分页，返回整个 queryset。
- `web/src/app/cmdb/api/configFile.ts` 的版本列表传 `page_size: -1`。
- 分页形状是 `{count, items}`。`configFiles/page.tsx` 的展开版本已经能读 `items`。

方案：

- 去掉 `page_size: -1`。请求 `page=1`、`page_size=20`，表格用 `count`。
- 对比和内容仍按版本 id 取，不依赖一次拉全量。

## 7. 拓扑

风险：中。

现状：

- 网络拓扑已有上限：服务端 `NETWORK_TOPO_NODE_LIMIT = 100`，前端 `NODE_LIMIT = 100`。超过后停止新增并标记 `truncated`。
- 应用拓扑 `build_application_topology` 按深度 BFS，默认深度在前端是 3（`APP_TOPO_DEFAULT_EXPAND_DEPTH`，可选 1–5，记在 `bk-lite:cmdb:app-topo-expand-depth`）。每一跳调用完整关联列表，返回里 `truncated` 写死为 `False`。前端再把全部节点 id 送给 `getApplicationResourceInstances`。

方案：

- 网络拓扑保持 100。补测试：画布节点不超过 `NODE_LIMIT`；闭合集合的 uuid 列表超过 100 时，请求发出前就拒绝。
- 应用拓扑在 `build_application_topology` 里把节点封顶 100。达到上限就停止 BFS，`truncated` 设为 true，连线只保留两端都在结果里的边。每一跳必须按当前实例和模型查询，禁止退回全图扫描。
- 前端默认深度改为 1。用户调高后仍写入现有 localStorage。展示已有的截断提示。`getApplicationResourceInstances` 只传接口返回的节点 id。
