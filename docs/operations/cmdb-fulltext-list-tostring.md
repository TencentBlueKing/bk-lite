# CMDB 全文检索：List 属性进入 toString 后接口 500

- 日期：2026-12-11
- 环境：`10.11.27.147`，企业版单机 compose，图库 FalkorDB（`compose-falkordb-1`，图名 `cmdb_graph`）
- 现象：CMDB「搜索」输入 `test` 后页面只显示「加载失败」
- 结论：统计接口自己返回 500。FalkorDB 的 `toString()` 不能处理 List。2026-12-04 把全文检索排除从「全局属性名」改成「模型 ID|属性 ID」之后，采集节点上对不上模型声明的 List 属性又被扫进 `toString()`。

---

## 1. 现场

页面是 CMDB 搜索结果页，关键词 `test`，精确匹配未勾选。结果区是红色「加载失败」和「重试」，没有模型 Tab。

前端 `web/src/app/cmdb/(pages)/assetSearch/page.tsx` 的 `handleSearch` 先调 `POST /cmdb/api/instance/fulltext_search/stats/`。这个请求失败时把 `searchError` 设为真，页面就只渲染「加载失败」。空结果走的是「暂无数据」，和这次不是同一条路径。

同一时刻服务端日志：

| 时间 (CST) | 接口 | 结果 |
|---|---|---|
| 2026-12-11 11:21:49 | `POST /api/v1/cmdb/api/instance/fulltext_search/stats/` | 500，2625 ms 之后另有一条 27695 ms |
| 2026-12-11 11:21:54 | 同上（重试） | 500，2626 ms |

异常：

```text
redis.exceptions.ResponseError: Type mismatch: expected Datetime, Date, Time, Duration, String, Boolean, Integer, Float, Null, or Point but was List
```

`compose-falkordb-1` 已 healthy 约两个月，服务端能连上 `cmdb_graph`。图库进程没有挂。

慢的那一次约 27 秒，是查询在撞上 List 之前已经把大量节点属性扫过一遍。`toString` 失败发生在执行期，不是 Cypher 编译期。

## 2. 查询怎么写的

统计、按模型分页、旧全文检索三条都走同一类条件，见 `server/apps/cmdb/graph/falkordb.py` 的 `full_text_stats`、`full_text_by_model`、`full_text`。Neo4j 客户端 `server/apps/cmdb/graph/neo4j.py` 是同一句式。

模糊匹配大致是：

```cypher
MATCH (n:instance)
WHERE ANY(key IN keys(n) WHERE
  <排除条件> AND
  n[key] IS NOT NULL AND
  toLower(toString(n[key])) CONTAINS toLower($search_term))
RETURN n.model_id, COUNT(n)
```

FalkorDB 的 `toString()` 只接受日期、字符串、布尔、数值、空值和 Point。属性值是 List 或 Map 时，这条查询直接失败，整个 stats 接口 500。

排除名单来自 `ExcludeFieldsCache`。会排除的字段类型是 `organization`、`user`、`enum`、`tag`、`table`，以及密码和文件。组织、标签、表格在图里经常就是 List。这些字段本来靠 `_display` 字符串参加检索，原值不该进 `toString()`。

## 3. 哪一次改动把它弄坏

提交 `b5803e7fd8`（2026-12-04，`fix(cmdb): 全文检索按模型排除原值，避免同名属性被全局跳过`）。

改动前，排除列表是全局属性名，插进查询里是：

```cypher
none(excluded IN ['organization', 'tag', 'table', ...] WHERE excluded = key)
```

只要属性名叫 `organization`，任何模型都会跳过，`toString()` 碰不到这份 List。

改动后，排除项变成 `模型ID|属性ID`，条件变成：

```cypher
none(token IN $fulltext_exclude_tokens
     WHERE token = (n.model_id + '|' + key))
```

只跳过「这个模型声明过的那个字段」。交换机上的表格字段 `sn` 不再把所有模型的字符串 `sn` 排除掉，这是这次提交要修的问题。

副作用：图里很多节点的 `model_id` 是采集资产类型（`docker`、`nic`、`postgresql` 等），不是声明了 `organization` 的 CMDB 模型。这些节点上仍有 List 型 `organization`。token 对不上 `host|organization` 这类条目，排除条件放行，`toString(List)` 抛错。

`toString(n[key])` 这句本身更早（2026-01-12 / 2026-01-14 参数化）就在。当时全局属性名排除把 List 挡在外面，所以搜索可用。12 月 4 日把挡板收窄之后，同一批图数据开始 500。

147 是 2026-12-08 和 2026-12-10 用 `wxc compose deploy` 拉的企业镜像，才跑到这版代码。FalkorDB 容器和数据目录没有随这次升级更换。2026-12-07 的资产列表排序提交不经过这条 Cypher。

## 4. 修复

保留按模型排除。`toString()` 的参数必须先收成标量或 `NULL`。

FalkorDB 的 `CASE` / `AND` **不会**把 `ELSE toString(n[key])` 从 List 的类型检查里摘出去。在 147 的 `cmdb_graph` 上实测：

| 写法 | 结果 |
|---|---|
| `NOT typeof(...) IN ['List', ...] AND toString(n[key])` | `Type mismatch ... was List` |
| `CASE WHEN typeof IN List THEN false ELSE toString(n[key])` | 同上 |
| `toString(CASE WHEN typeof IN 标量 THEN n[key] ELSE NULL END)` | 通过 |

所以 FalkorDB 用：

```cypher
ANY(key IN keys(n) WHERE
  <现有的模型排除条件> AND
  n[key] IS NOT NULL AND
  toLower(toString(
    CASE WHEN typeof(n[key]) IN
      ['String', 'string', 'Integer', 'integer', 'Float', 'float',
       'Boolean', 'boolean', 'Datetime', 'Date', 'Time', 'Duration', 'Point']
    THEN n[key] ELSE NULL END
  )) CONTAINS toLower($search_term)
)
```

Neo4j 用同样的包一层：

```cypher
toString(CASE WHEN n[key] IS :: LIST OR n[key] IS :: MAP THEN NULL ELSE n[key] END)
```

`full_text_stats`、`full_text_by_model`、`full_text` 三处，以及 Neo4j 对应实现，一起改。

这样同时成立：

- 模型上声明过的表格、组织、标签字段，原值仍按模型跳过，检索继续走 `_display`。
- `model_id` 对不上模型声明、但带着 List 的实例，不再执行 `toString(List)`，stats 不再 500。
- 其他模型上的字符串 `sn` 仍然能被搜到。

回归必须带一个**不匹配**的 List 节点。只放「字符串命中 + List」时，`ANY()` 可能在字符串上提前结束，掩盖 `toString(List)`。

## 5. 性能

类型判断只让查询能跑完。语句仍是 `MATCH` 全图，再对每个标量属性做 `CONTAINS`，用不上索引。现场 27 秒是扫到 List 之前已经走了很久。

真正拖时间的是排除名单：`none(token IN $fulltext_exclude_tokens WHERE token = (n.model_id + '|' + key))` 对每个字段把 673 条 token 扫一遍。147 上 `stats("test")` 约 70 秒；排除条数为 0 时约 0.3 秒。

已改成 `NOT ((n.model_id + '|' + key) IN $fulltext_exclude_tokens)`，每个字段只拼接一次。搜索页的 `by_model` 可传 `include_count=false`，用 stats 里的条数做分页，避免再 COUNT 一遍。

若要把它变成可预期的查询时间，应把可搜内容收成一个字符串再索引，而不是继续扫 `keys(n)`：

- 写入时维护搜索串，内容是 `inst_name` 加上各 `_display`。
- 用 FalkorDB 全文索引查这个字段。
- 统计和分页走索引结果。

这一步要改写入路径，和上面的止血分开做。

## 6. 状态

2026-12-11 代码已改：`server/apps/cmdb/graph/falkordb.py`、`neo4j.py`，并补了单测和真实图库回归。

2026-12-11 晚：排除条件改为 `NOT (expr IN $list)`，`by_model` 支持 `include_count=false`。已热补丁到 147：`cache.py` / `falkordb.py` / `neo4j.py`，`supervisorctl restart app`。容器内 `full_text_stats("test")` **0.83 秒 / 879 / 19 模型**（改前约 67–75 秒）。下次拉镜像会冲掉，正式修复仍要进镜像。

已热补丁到 147 的 `compose-server-1`（明文覆盖 Pyarmor 加固文件，只 `supervisorctl restart app`，没有整容器重建）。原件在宿主机 `/tmp/cmdb-ft-bak/`。容器内 `full_text_stats("test")` 返回 878 / 19 个模型，不再 500。下次拉镜像会把补丁冲掉，正式修复仍要进镜像。
