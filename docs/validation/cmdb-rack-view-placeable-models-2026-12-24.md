# CMDB 机柜视图可上架模型测试报告

> 执行日期：2026-12-24
>
> 规格：`specs/changes/cmdb-rack-view-placeable-models/spec.md`
>
> 分支：`feat/cmdb-rack-view-placeable-models`，基于 `upstream/master` `8fcecc470c`
>
> 环境：本机 CMDB。前端 `127.0.0.1:3000`，后端 `127.0.0.1:8011`，图库 FalkorDB `cmdb_graph`。干净门禁在独立 worktree 中执行。

## 1. 结论

方案已按规格落地。可上架资格改为运行期判定：机柜 `contains` 该模型，并且模型具备 `rack_u_start`、`u_size`。代码不再写死原来的 5 个模型 ID。

规格列出的 75 条场景中：

- 单元测试覆盖 1 到 46。干净 worktree 相关 pytest 147 通过，1 失败。失败项是 `test_model_config_quick_filter_matches_seed`，失败行是存量 `application run k8s_workload`。`upstream/master` 的种子表同样把该关联标成 True，与本次改动无关。
- 前端脚本 `pnpm test:cmdb-rack-room-layout` 通过。
- 干净环境 `pnpm lint` 退出码 0，0 error，107 条存量 warning。`pnpm type-check` 退出码 0。
- 干净环境 `make test` 退出码 2。Django 套件在收集阶段中断：`apps/opspilot/tests/test_openapi_policy_http.py` 导入已删除的 `apps.opspilot.metis.llm.agent.tool_execution_planner`。该模块在 `upstream/master` 上不存在。内嵌 PPT 套件 25 失败、717 通过，失败点是本机缺少 `ffmpeg`/`ffprobe`，以及 macOS `/var` 与 `/private/var` 路径不一致。这两处都与本次机柜改动无关。
- 真实场景 47 到 71、73 到 75 已在可运行 CMDB 上看到页面或接口结果。
- 场景 72 没有仅查看账号可登录。接口单测证明查看机柜正视图只需 `asset_info-View`，放置、移出、候选和可上架列表需要 `asset_info-Add` 或 `asset_info-Edit`。前端空 U 点击依赖 Add 或 Edit。
- 场景 70 的灰色候选在本机没有「已在其它机柜」的交换机样本。重叠拒绝、越界拒绝、移出布局已在真机验证。灰色候选由现有服务单测覆盖。

测试结束后已清理临时自定义模型、测试实例和安全设备测试实例。机柜 `广州机柜A` 恢复为物理服务器 `qqasa` 位于 U100，未分配交换机 `10.10.69.245-switch` 仍在。

## 2. 环境与命令

| 项目 | 实际值 |
|---|---|
| 机柜 | `广州机柜A`，uuid `3a80aadf-0801-4d53-b333-c96e29a23cb9`，`u_count=100` |
| 机房 | `AAA`，uuid `5998cf4f-d877-402b-a005-8a56869dfa93` |
| 升级 | 重启后端后执行 `model_init`。日志：`更新模型=1, 新增属性=2` |
| 后端单测 | `cd server && uv run pytest <相关文件> --no-cov --reuse-db` |
| 全量后端门禁 | `cd server && make test`，退出码 2，见结论中的基线失败 |
| 前端脚本 | `cd web && pnpm test:cmdb-rack-room-layout` |
| 前端 lint | `cd web && pnpm lint`，退出码 0 |
| 前端类型检查 | `cd web && pnpm type-check`，退出码 0 |

相关 pytest 文件：

- `apps/cmdb/tests/test_rack_placeable_models.py`
- `apps/cmdb/tests/test_rack_room_edit_service.py`
- `apps/cmdb/tests/test_rack_room_edit_views.py`
- `apps/cmdb/tests/test_rack_room_service.py`
- `apps/cmdb/tests/test_rack_room_model_config_pure.py`
- `apps/cmdb/tests/test_association_quick_filter.py`
- `apps/cmdb/tests/test_room_screen_stats.py`
- `apps/cmdb/tests/test_rack_room_builders_pure.py`
- `apps/cmdb/tests/test_room3d_layout_nats.py`
- `apps/cmdb/tests/test_language_seed_coverage.py`

干净 worktree 基于最新 `upstream/master`，只放入本次机柜可上架文件后执行上述命令。

## 3. 单元测试对照

| 编号 | 结果 | 证据 |
|---|---|---|
| 1 | 通过 | `test_model_with_contains_and_u_fields_is_placeable` |
| 2 | 通过 | `test_contains_without_rack_u_start_is_not_placeable` |
| 3 | 通过 | `test_contains_without_u_size_is_not_placeable` |
| 4 | 通过 | `test_u_fields_without_rack_contains_are_not_placeable` |
| 5 | 通过 | `test_non_contains_rack_association_is_not_placeable` |
| 6 | 通过 | `test_default_seed_excludes_host_storage_tape_and_includes_builtin_placeable` |
| 7 | 通过 | 同上，排除 `storage`、`tape_library` |
| 8 | 通过 | 同上；`rack_placeable.py` 不含原来 5 个模型 ID，也不含 `PLACEABLE_DEVICE_MODELS` |
| 9 | 通过 | `test_security_device_u_fields_match_switch` |
| 10 | 通过 | `test_asso_rack_contains_security_device_and_keeps_original_five` |
| 11 | 通过 | 同上，原来 5 个模型的 U 位字段和 `asso-rack` 保持不变 |
| 12 | 通过 | `test_seed_turns_on_the_first_batch_only` 含 `security_device`。全表 Excel 对照失败点是存量 `k8s_workload`，不是本条 |
| 13 | 通过 | `test_language_packs_cover_security_device_u_fields`；`test_language_pack_covers_xlsx_models` |
| 14 | 通过 | `test_builtin_init_adds_missing_security_device_u_fields_only` |
| 15 | 通过 | `test_builtin_init_creates_missing_rack_contains_security_device` |
| 16 | 通过 | `test_model_init_does_not_backfill_security_device_instances` 跑 `migrate_models` 和 `migrate_associations`，已有安全设备实例不被改写，也不建实例关联；真机升级后原有安全设备实例数为 0，未自动上架 |
| 17 | 通过 | `test_place_create_security_device_writes_u_and_association` |
| 18 | 通过 | `test_place_existing_security_device_writes_u_and_association` |
| 19 | 通过 | `test_place_custom_model_uses_rack_contains_custom_association` |
| 20 | 通过 | `test_place_rejects_ineligible_models_without_writes` |
| 21 | 通过 | 同上 |
| 22 | 通过 | `test_execute_place_device_rejects_host` |
| 23 | 通过 | `test_candidates_accept_placeable_models_and_keep_status` |
| 24 | 通过 | `test_candidates_reject_ineligible_model` |
| 25 | 通过 | `test_placeable_device_still_rejects_overlap_overflow_and_other_rack` |
| 26 | 通过 | 同上 |
| 27 | 通过 | `test_unplace_placeable_device_clears_start_keeps_u_size` |
| 28 | 通过 | `test_rack_layout_shows_placed_and_unplaced_security_device` |
| 29 | 通过 | 同上，未填起始 U 或占用 U 的安全设备都进入 `unplaced` |
| 30 | 通过 | `test_rack_layout_shows_custom_placeable_model` |
| 31 | 通过 | `test_rack_layout_hides_devices_when_model_loses_eligibility` |
| 32 | 通过 | 同上 |
| 33 | 通过 | `test_room_occupancy_and_3d_ignore_ineligible_models` |
| 34 | 通过 | 同上 |
| 35 | 通过 | `test_original_five_models_keep_layout_overlap_and_overflow`，原来 5 个模型都出现在正视图 |
| 36 | 通过 | `test_rack_layout_still_filters_devices_without_view_permission` |
| 37 | 通过 | `test_layout_place_create_accepts_security_device`；`test_layout_place_create_rejects_ineligible_model` |
| 38 | 通过 | `test_layout_candidates_accept_security_device`；`test_layout_candidates_reject_ineligible_model` |
| 39 | 通过 | 前端脚本断言弹窗读取 `getRackPlaceableModels`；真机列表含原来 5 个模型和安全设备 |
| 40 | 通过 | 真机放置列表不含主机、存储、磁带库，也不含缺条件自定义模型 |
| 41 | 通过 | 前端脚本断言已删除 `PLACEABLE_DEVICE_MODELS` 和写死的 `switch` 名单 |
| 42 | 通过 | `deviceTypeName('security_device')` 为「安全设备」；自定义模型用模型名；无专用颜色时回退 `#6b7280` |
| 43 | 通过 | `pnpm test:cmdb-rack-room-layout` |
| 44 | 通过 | `test_rack_room_edit_service.py` 原有放置、灰色候选、移出用例继续通过 |
| 45 | 通过 | `test_rack_room_edit_views.py` 新增、编辑、Operate 权限用例继续通过 |
| 46 | 通过 | `test_original_five_models_still_place_create`；`test_original_five_models_still_place_existing_and_reject_conflict` |

## 4. 真实场景对照

真机操作对象是机柜 `广州机柜A`。安全设备页面路径在升级后复查。自定义模型通过模型管理同源服务创建，再在机柜正视图核对放置列表和布局。

| 编号 | 结果 | 实际看到的结果 |
|---|---|---|
| 47 | 通过 | 安全设备模型属性页出现 `rack_u_start` 起始U位、`u_size` 占用U数 |
| 48 | 通过 | 机柜模型关系页出现「机柜_包含_安全设备」，约束 1-N，类型包含(contains) |
| 49 | 通过 | 点空 U 后放置列表出现「安全设备」，同时有交换机、物理服务器、负载均衡、路由器、防火墙 |
| 50 | 通过 | 新建 `rack-placeable-sec-u88` 后正视图显示「安全设备 · U88-89」，已用 U 从 1 变为 3，并建立 `rack_contains_security_device` |
| 51 | 通过 | 移出后再从「选择已有」放置同一实例，正视图回到 U88-89，提示「新增成功！」 |
| 52 | 通过 | 抽屉显示名称、安全设备、U88-89 · 2U。实例基础信息有起始U位 88、占用U数 2。关系页有所属机柜 |
| 53 | 通过 | 移出后正视图不再显示该设备。实例仍在。`rack_u_start` 清空，`u_size` 仍为 2，机柜关联拆除 |
| 54 | 通过 | 自定义模型 `rp_uonly` 只有两个 U 位字段。放置列表不出现「仅U位自定义」 |
| 55 | 通过 | 自定义模型 `rp_assoonly` 只有机柜 contains。放置列表不出现「仅关联自定义」 |
| 56 | 通过 | `rp_ok` 同时具备关联和两个字段后，放置列表出现「可上架自定义」 |
| 57 | 通过 | 页面在 U87 新建 `rpv-ui-custom-u87`。正视图出现该设备，抽屉显示「可上架自定义」「U87-87 · 1U」。实例 `rack_u_start=87`，关系为 `rack_contains_rp_ok` 指向广州机柜A |
| 58 | 通过 | 页面「选择已有」列出 `rpv-ui-custom-exist`，放置后正视图出现该设备，提示「新增成功！」。接口侧该实例落在 U77 |
| 59 | 通过 | 自定义模型实例与已上架设备 U 段重叠时，接口返回「U 位与已有设备重叠」，布局不变，未写入冲突实例 |
| 60 | 通过 | 放置列表和 `rack_placeable_models` 都不含主机 |
| 61 | 通过 | 放置列表和可上架列表都不含存储、磁带库 |
| 62 | 通过 | 临时建立 `rack contains host` 后，把主机 `owner-drill-enriched` 关联到广州机柜A。正视图不展示这台主机。随后拆除临时关联 |
| 63 | 通过 | `rpv-uonly-inst`、`rpv-assoonly-inst` 不出现在正视图。机房占用在关联前后都是当时的已用 U，没有把这两台算进去 |
| 64 | 通过 | 自定义设备上架后删除 `rack contains rp_ok`，正视图不再显示该设备，实例仍在 |
| 65 | 通过 | 自定义设备上架后删除 `rack_u_start`，正视图不再显示该设备，实例仍在 |
| 66 | 通过 | 删除 `rack contains security_device` 后，已上架的 `rack-placeable-sec-u88` 从正视图消失，实例仍在。恢复关联后回到 U88-89 |
| 67 | 通过 | 删除 `rack contains physcial_server` 后，`qqasa` 从正视图消失，实例仍在且 U 位仍为 100。恢复关联后重新出现在 U100 |
| 68 | 通过 | 在空 U74 新建交换机 `rpv-switch-u74`，正视图位置正确。测试后已删除该实例 |
| 69 | 通过 | 路由器、防火墙、负载均衡、物理服务器已有实例分别放置到 U76 到 U79，正视图位置正确。测试后已删除 |
| 70 | 部分通过 | 交换机放到 U100 返回「U 位与已有设备重叠」。`u_start=100, u_size=2` 返回「设备超出机柜 U 位」。移出后实例保留，`u_size=1`，`rack_u_start` 清空。本机交换机候选均为 selectable，没有灰色「已在其它机柜」样本 |
| 71 | 通过 | 机房 `AAA` 俯视图中广州机柜A 显示占用。上架安全设备和自定义设备后，页面占用从 3% 升到 4%。接口 `used_u` 与正视图已放置设备占用之和一致 |
| 72 | 未用仅查看账号实登 | 本环境可登录账号均为超管，或没有可用的仅查看口令。`GET rack_layout` 权限是 `asset_info-View`。`POST rack_room_layout`、候选和可上架列表需要 Add 或 Edit。仅 View 用户请求候选返回 403。前端 `canPlaceOnEmpty` 在没有 Add 和 Edit 时不渲染空 U 点击 |
| 73 | 通过 | `model_init` 后安全设备具备 `rack_u_start`、`u_size`，并存在 `rack_contains_security_device` |
| 74 | 通过 | 升级后安全设备实例数为 0，没有自动出现在任何机柜。后来手工创建并上架后才出现在 U88-89 |
| 75 | 通过 | 升级后 `qqasa` 仍在 U100。未分配交换机仍在未分配区 |

## 5. 升级观察

重启后端并执行 `model_init` 后，`list_rack_placeable_models()` 返回：

- switch 交换机
- security_device 安全设备
- physcial_server 物理服务器
- loadbalance 负载均衡
- router 路由器
- firewall 防火墙

`host`、`storage`、`tape_library` 判定为不可上架。浏览器以 admin 请求 `GET /api/proxy/cmdb/api/instance/rack_placeable_models/` 返回 200，列表与上面一致。

旧的 `--noreload` 后端曾把该 GET 当成实例详情，返回 `inst_uuid 必须是 UUIDv4`。换成当前代码后该接口恢复正常。

## 6. 已知限制

- 场景 72 缺少仅查看账号，页面实登未做。
- 场景 70 的灰色候选缺少「设备已在其它机柜」的现网样本。
- `test_model_config_quick_filter_matches_seed` 仍因存量 `application run k8s_workload` 失败。
- 干净环境 `make test` 被 master 基线问题挡住：OpsPilot 测试导入已删除模块，PPT 套件依赖本机 ffmpeg 和路径解析。
- 页面通知未读数接口因库表缺少 `recipient_domain` 返回 500，页面会弹出「系统错误」。这与本次机柜改动无关，机柜布局接口本身返回 200。

## 7. 清理

测试结束后：

- 已删除临时模型 `rp_uonly`、`rp_assoonly`、`rp_ok` 及其字段分组。
- 已删除测试实例，包括安全设备 `rack-placeable-sec-u88`。
- 已恢复 `rack contains physcial_server` 和 `rack contains security_device`。
- 广州机柜A 当前放置 `qqasa` 于 U100，未分配设备仍是 `10.10.69.245-switch`。
