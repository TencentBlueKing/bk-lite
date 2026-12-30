# 监控指标查询按内部名合并指标并按实例匹配采集模板

Status: done

## Problem Statement

运营分析的「监控指标查询」要求用户先知道实例用了哪个采集模板，再在很长的指标下拉里选出带插件名的那一项。选错模板时，监控中心可以有数，这张图却是空的。

同一监控对象下，不同采集模板会各自登记同名指标。交换机大约有一百个 SNMP 模板，许多中文名只靠插件后缀区分。公共接口指标还会把 32 位和 64 位流量登记成同一个中文名，下拉里出现两行完全一样的选项。用户既要认插件，又要在同名项里猜。

指标下拉目前只依赖监控对象，不看已选实例。查询只使用用户选中的那一条指标编号，而这条指标的查询语句已经写死了采集类型。

## Solution

用户先选监控对象和实例，再选指标。指标下拉只列出这些实例实际用得上的指标，同一个内部名只出现一项，不再要求用户识别采集模板。

查询时系统按每台实例实际生效的采集插件，找到同名指标再取数；混选不同模板的实例时，静默跳过没有该指标的实例并正常返回其余实例的数据。32 位和 64 位流量仍是两项，并在名称里写明位数。已经保存的旧图继续兼容旧指标编号，打开配置不会清空，运行时仍能出数。

监控中心、告警策略、OpsPilot 的指标目录，以及其他监控查询接口，保持现在的完整列表和按编号查询。

## User Stories

1. As a 运营分析使用者, I want 先选实例再看到这些实例能查的指标, so that 我不用先去查实例用了哪个采集模板。
2. As a 运营分析使用者, I want 同一个内部指标在下拉里只出现一次, so that 我按「要看什么」选择，而不是在几十行同名项里挑选。
3. As a 运营分析使用者, I want 选对实例和指标后查出该实例实际插件上的数据（包括 K8s 等仅上报实例和挂了多插件的主机/进程）, so that 监控中心有数时，这张图不再因为选错模板或无采集配置而空白。
4. As a 运营分析使用者, I want 32 位和 64 位流量仍分成两项并写明位数, so that 我不会把两种计数器当成同一个指标。
5. As a 运营分析使用者, I want 一次选中不同模板的实例时仍能查出同名指标, so that 不同厂商或型号的设备可以放在同一张图里对比。
6. As a 运营分析使用者, I want 已保存的旧图继续兼容原来的指标编号且打开重存不会清空, so that 升级后不用逐个重配图表。
7. As a 运营分析使用者, I want 混选设备时系统自动跳过没有该指标的实例而不打断整张图, so that 下拉里选得到的指标都能直接出图。
8. As a OpsPilot 或其他监控调用方, I want 继续拿到按模板展开的完整指标目录, so that 这次改动不影响运营分析以外的用法。
9. As a 运营分析使用者, I want 一次最多选 5 个指标同图或同表查询, so that 我可以把 CPU 和内存这类不同单位的指标放在一起看。
10. As a 运营分析使用者, I want 已保存的单选旧图不重存也能出数，打开配置时自动按多选回显且不清空旧指标, so that 升级后不用逐个重配。
11. As a 运营分析使用者, I want 「监控指标查询」的时间范围成为画布顶部共用的 `time` 筛选，默认最近 6 小时且必填, so that 这张图和其他时间筛选数据源用同一个全局时间框。
12. As a 运营分析使用者, I want 已保存但未重存的旧图继续按原来的 `time_range` 出数，打开重存时回显原值并默认关掉时间联动, so that 升级后不会被画布全局时间覆盖或清空。

## Implementation Decisions

- 改动落在三条内置数据源及其背后的监控查询能力上：监控指标查询、监控指标列表、监控指标维度。不改指标表结构，不改指标按「监控对象 + 采集模板 + 内部名」入库的方式。
- 合并键是指标内部名，不是中文展示名。`interface_ifInOctets` 与 `interface_ifHCInOctets` 保持两项。`cpu_usage_percent` 与 `device_cpu_usage` 也保持两项。
- 监控指标列表（`monitor_metrics`）复用现有 `compact` 作为运营分析精简与合并开关，不再增加独立的 `collapse_by_name`。不传 `compact` 或 `compact` 为假时，仍返回每个模板一行的完整目录，字段、排序、默认 `display_name` 与 `option_label` 保持不变；OpsPilot 继续走默认目录。
- `compact=true` 时直接走按实例过滤和按内部名合并：未传 `instance_ids` 或为空时返回空列表，不返回全量精简目录；传入 `instance_ids` 时按当前用户校验实例权限，按有效插件取并集、按内部名合并，并返回精简字段（含 `legacy_ids`）。不再保留「`compact=true` 且不传 `instance_ids` 返回全量精简列表」的旧行为。
- 监控指标列表的选项查询同时依赖监控对象和实例范围。未选实例时不返回全量目录，表单提示先选实例。实例范围沿用现有上限，最多 50 个。
- 选项联动链路变为「监控对象 → 实例 → 指标 → 维度」4 级，将前端/配置校验的选项联动深度上限（`MAX_OPTIONS_QUERY_CHAIN_NODES`）从 3 提高到 4；全局筛选与 AI 搭盘同步遵守新的 `instance_ids` 依赖关系。
- 仅在 `compact=true` 且传入 `instance_ids` 查询指标目录时，必须按当前用户（`user_info`）校验实例权限；存在无权访问的实例时直接拒绝，防止通过实例 ID 探测其他组织的采集插件。`compact` 关闭时忽略 `instance_ids`，仍返回完整目录，响应不随实例变化。
- 实例可用的采集插件沿用监控中心现有有效插件判定（`MonitorEffectivePluginService`）：以该实例去重后的「`CollectConfig` 对应插件（含 `monitor_plugin` 为空时按 `(collector, collect_type)` 映射，且派生子实例继承父实例配置）∪ 监控库实际已上报插件」为准。确保 K8s Cluster/Pod/Node、派生子对象、手动创建及仅上报型实例都能正常贡献和查询指标。
- 多台已选实例的指标下拉取各自有效插件指标的并集。
- 合并后的选项值仍是一个真实指标编号，按稳定规则取该内部名下的代表编号（如最小 `id`），并在合并选项中附带该内部名下被合并的所有旧编号列表（如 `legacy_ids`）。
- 仅在 `compact=true` 时，选项名使用本地化中文名，不再附加插件名；公共接口流量名称走 `snmp_ifmib_capability.py` 的 32 位 / 64 位目录，不走会被旧翻译覆盖的模板文案。合并后如果不同内部名仍得到同一个中文名，选项名后附内部名，避免再次出现无法区分的两行。
- 打开旧图时，前端选项对齐与回显同时识别代表编号和 `legacy_ids`；已保存的旧编号能自动对上对应的合并项，不被 reconcile 清空。内置数据源的选项依赖（`inputConfig` 中的选项源与引用参数）以当前内置数据源定义为准，不被旧组件保存的 `inputConfig` 快照覆盖。
- 监控指标查询（`query_monitor_metric`）接收指标编号，兼容旧图的单个编号（整数或字符串）和新的多选列表。无论收到代表编号还是旧编号，都先解析出内部名，再按每台实例实际生效的插件换成对应模板下的同名指标后查询。不把不同模板的查询语句拼成一条，也不去掉语句里的采集类型。
- 一次最多选择 5 个指标（`METRIC_SELECTION_MAX = 5`）。请求列表按去重前长度卡住，超过 5 个返回明确错误。空值或空数组时，`query_monitor_metric` 返回「指标不能为空」，`list_metric_dimensions` 返回空列表。
- 每个传入编号必须存在且属于当前监控对象。先解析内部名并按内部名去重，保持请求顺序，避免代表编号和旧编号重复查询。整次请求只计算一次 `plugin_ids_by_instance`，供所有选中指标复用。
- 每个指标自己内部仍按 `normalize_metric_unit` 做跨插件单位一致性校验。不同指标之间不拦截单位差异；每条返回行写入该指标自己归一化后的 `unit`。不改前端图表双轴逻辑。
- 每个指标各自按实例解析、按模板分组、同实例多插件沿用现有合并策略。没命中该指标的实例静默跳过。某个选中指标在全部已选实例上均无命中时静默跳过该指标；所有选中指标均无命中时返回空结果。
- 20 条序列、1000 点、回包大小和 15 秒超时预算按所有选中指标合计执行。
- 只选 1 个指标时，`series` 生成规则与现在完全一致。选多个指标时，在 `series` 前缀拼上该指标的折叠本地化展示名。返回行新增 `metric_name` 和 `metric_label`，展示名走与下拉一致的 IF-MIB 32/64 位与撞名规则。
- 同一台实例挂载同一插件的多条采集配置时按插件去重；同一台实例的多个插件都登记了同一内部名时（如 Host / Host Remote / Windows WMI 或 Process 三插件），不整次失败，沿用监控中心对同名多插件的合并查询策略。
- 混选不同模板的实例时，若部分已选实例没有该内部名，查询静默跳过这些实例、不报错也不额外提示，正常返回其余实例的曲线；若所选的全部实例都没有该内部名，按无数据处理（返回空结果）。
- 所选实例命中的模板相同时，仍只发一次监控库查询。命中多个模板时，按模板拆开查询，各自保留现有 PromQL 聚合（当前「实例合并」为同一实例内聚合），在应用层仅拼接序列、不做二次 avg/sum/max/min；序列身份按各自实际指标的 `instance_id_keys` 解析；合并后的序列数（20）、点数（1000）、回包大小与 15 秒超时预算仍走现有上限。
- 单位取实际参与查询的各实例指标单位。比较前只在运营分析查询路径把同义写法归一到标准单位：空白与 `none`、`%` 与 `percent`（0–100，不含 `percentunit`）、`short` 与 `counts`，以及单位常量里的展示符号。枚举 JSON 保持原样比较。归一化后仍不一致时失败，不把不同单位画进同一条结果。
- 维度列表（`list_metric_dimensions`）收到单个 `metric_id` 且不传 `instance_ids` 时保持原行为；收到多个 `metric_id`（无论是否传 `instance_ids`）时，校验权限并返回所有命中指标声明维度的交集。传入 `instance_ids` 时，按各已解析指标声明的维度名取交集（交集为空时返回空列表，图表仍可正常查询但维度过滤不可用）。传入维度过滤条件时，须被所有实际参与查询的命中指标共同声明，否则查询失败，不忽略该条件继续查。
- 内置数据源定义随 `batch_init` / `init_builtin_canvases`（及 `init_source_api_data --force-update`）同步覆盖。内置「监控指标列表」固定传 `compact=true`，并依赖 `monitor_obj_id` 与 `instance_ids`。自定义数据源即使调用同一个监控接口，只要不传 `compact` 或 `compact` 为假，就保持旧目录。
- 内置「监控指标查询」的 `metric_id` 改为多选，默认 `[]`，`multiple: true`，`maxCount: 5`，仍为 `filterType: "params"`，保留先选实例提示。`field_schema` 声明 `metric_name` 与 `metric_label`。
- 内置「监控指标查询」的时间范围参数改为 `name: "time"`、`type: "timeRange"`、`filterType: "filter"`、`alias_name: "时间范围"`、`required: true`，默认值 `360`（最近 6 小时，与页面时间预设和网关相对分钟换算一致）。其他内置数据源的 `time` / `time_range` 定义不改。
- `query_monitor_metric` 同时接收 `time` 和旧参数 `time_range`：非空 `time` 优先，否则回退 `time_range`；两者都空仍按现有时间范围校验失败。运营分析网关对 `monitor/query_monitor_metric` 把旧请求里的 `time_range` 映射到 `time`，再走同一套 `timeRange` 转换与校验。
- 未重存的旧图继续用快照里的 `time_range` 出数，请求侧映射为 `time`，不跟随画布全局时间。重新打开编辑时，把非空旧 `time_range` 回显到 `time`，并把 `time__timeRange` 联动默认设为关闭，避免一打开就被全局时间覆盖；用户可再手动打开。新建组件默认开启联动。普通图和组合图两条路径都按此处理。重存后快照改为 `time`。分享查询白名单仅在 `monitor/query_monitor_metric` 且组件快照仍含 `time_range` 时额外允许请求里的 `time`，同时继续接受 `time_range`；其他数据源和未声明参数仍拒绝。
- AI 搭盘在 `time` 未显式填写时自动落到声明默认值 `360`，不改动 AI 搭盘对其他数据源 `filter` 参数的通用逻辑。
- 内置数据源目录的 `multiple` 与 `maxCount` 优先于旧组件保存的 `inputConfig` 快照。打开单选旧图或发请求前，多选参数若仍是标量，自动转为单元素数组，再经 `legacy_ids` 对齐回显。
- 跨模块隔离：按实例重找和拆查合并只写在 `query_monitor_metric` 内，禁止修改 `AuthorizedMetricQueryService.prepare` 的默认行为；不改 `query_metric_range_scoped`、`query_monitor_data_by_metric`、监控中心网页指标列表、告警策略选指标及 OpenAPI。
- 实例、序列、点数上限保持 50、20、1000。合并和按模板拆查都不得突破这些上限。

## Testing Seams

- `monitor_metrics`：默认目录不变；`compact=true` + `instance_ids` 的合并、权限、未选实例、仅上报实例。
- `query_monitor_metric`：旧编号重找、多模板拆查拼接、同实例多插件、静默跳过、单位与维度失败；单值兼容、多选 2～5 个、超过 5 个拒绝、空数组拒绝、同内部名去重、`plugin_ids_by_instance` 只算一次、单选 `series` 不加前缀、多选 `series` 带指标前缀、不同指标不同单位放行、合计序列与超时预算。
- `list_metric_dimensions`：无 `instance_ids` 原行为；有 `instance_ids` 时交集；多选指标取维度交集；空数组返回空列表；无权实例拒绝。
- 内置种子、AI 选项对齐、前端 4 级级联、`legacy_ids` 回显、内置 `inputConfig` 不被旧快照覆盖；内置 `multiple`/`maxCount` 覆盖旧单选快照；旧单值标量转数组后回显不清空。
- 「监控指标查询」时间筛选：种子 `time` / `filter` / 必填 / 默认 `360`；网关与查询同时接受 `time` 和旧 `time_range`；旧图未重存继续出数，含分享态白名单放行迁移后的 `time`；打开回显并默认关闭联动；新建默认联动；AI 搭盘未填写时落到默认 `360`。
- 回归：OpsPilot 默认 `monitor_metrics`、`query_metric_range_scoped`、`AuthorizedMetricQueryService.prepare`。

## Completion Evidence

- 后端：`test_metric_name_collapse.py`、`test_generic_query.py`、`test_nats_monitor_handlers.py`、`test_generic_query_seed.py`、`test_metric_option_legacy_ids.py`、`AuthorizedMetricQueryService` 回归与 OpsPilot `test_monitor_tools.py` 共 308 项通过，含单值兼容、多选上限、同内部名去重、插件映射只算一次、多选 series 前缀、不同单位放行、合计序列与超时预算、维度交集。
- 前端：内置 `multiple`/`maxCount` 覆盖旧快照、旧单值转数组并经 `legacy_ids` 回显、AI 搭盘多选指标提案相关 vitest / tsx 通过；`pnpm test:ops-analysis-i18n`、`pnpm lint` 无 error、`pnpm type-check` 通过。
- 产品决策调整：去掉独立 `collapse_by_name`，`compact=true` 同时承担精简字段、按实例过滤和按内部名合并；未选实例时返回空列表。运营分析「监控指标查询」支持一次最多 5 个指标。

## Non-goals

- 不按中文名合并不同内部名。
- 不修改前端折线/柱状图双轴逻辑。
- 不将 `metric_id` 改为全局筛选。
- 不修改监控中心网页指标列表、告警策略选指标、OpsPilot 指标目录与查数、OpenAPI 指标目录。
- 不修改 `AuthorizedMetricQueryService.prepare` 默认行为、`query_metric_range_scoped` 或 `query_monitor_data_by_metric`。
- 不修改指标表结构、公共接口指标入库逻辑或插件语言包翻译文件。
- 不在实例选项上展示采集模板名称。
