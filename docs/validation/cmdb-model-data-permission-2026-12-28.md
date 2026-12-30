# CMDB 资产模型数据权限测试报告

> 执行日期：2026-12-28
>
> 规格：`specs/changes/cmdb-model-data-permission/spec.md`
>
> 测试方案：`specs/changes/cmdb-model-data-permission/test-plan.md`
>
> 分支：`fix/p398_1313-model-data-permission`，基于 `upstream/master` `dc23818928802bf70c073637c272b9aef61444e7`
>
> 工作树：`.worktrees/p398_1313-fix`

## 1. 结论

只授权查看某个分类下的一个模型时，列表、详情、编辑、删除、唯一规则、导出和导入已经按这份授权生效。同分类未点名模型和其他分类模型不再因为错误的父模块读取或模型 ID 子键读取而放开。

自动化 52 条模型权限用例通过。相关回归在修好本机 FalkorDB 连接后全部通过。本机图库真实场景 18 条通过。页面登录、资产页左侧树和客户现场未跑，不记为通过。2026-12-29 的续测结果见 `docs/validation/cmdb-model-data-permission-2026-12-29.md`。

`p398_1311` 的实例数量过滤保持现状，本单没有修它。

## 2. 环境

| 项目 | 实际值 |
|---|---|
| 代码 | worktree `.worktrees/p398_1313-fix` |
| PostgreSQL | `127.0.0.1:5432`。单测用 `test_bklite`。真实场景用独立库 `p3981313_live` |
| FalkorDB | 本机容器 `codex-cmdb-uuid-falkordb`，`127.0.0.1:6380`，图 `cmdb_graph` |
| 图库现状 | 251 个内置模型，全部挂在默认组织 `1`。`host` 属于 `host_manage`，同分类还有 `aix`、`hpux`、`domestic_linux` |
| 后端 8011 | 未启动 |
| 前端 3000 | 主工作区进程在听，不是本修复分支 |
| NATS 4222 | 未启动。LLM 用例直接调进程内 handler |

本机用户库 `bklite` 缺少 `system_mgmt_group.is_builtin`，不能拿来跑当前 master 代码。真实场景改走独立库，没有改用户本机 `bklite`。

验收模型没有挂默认组织。内置 `host` 挂在默认组织上，列表里仍按公共查看出现，不能用来证明点名授权。

## 3. 自动化

命令都在 worktree 的 `server/` 下执行。数据库和密码走本机覆盖，不连 `10.10.*`。

```bash
pytest apps/cmdb/tests/test_model_data_permission.py --no-cov --reuse-db -q
```

结果：52 passed。

相关回归：

```bash
pytest apps/cmdb/tests/test_model_views.py \
  apps/cmdb/tests/test_cmdb_permission_picker.py \
  apps/cmdb/tests/test_permission_util.py \
  apps/cmdb/tests/test_context_permission.py \
  apps/cmdb/tests/test_field_group_views.py \
  apps/cmdb/tests/test_openapi_cmdb_catalog.py \
  apps/cmdb/tests/test_open_api_model_views.py \
  apps/cmdb/tests/test_nats_llm_handlers.py \
  apps/cmdb/tests/test_cmdb_module_list_language.py \
  apps/cmdb/tests/test_instance_views.py \
  apps/cmdb/tests/test_model_views_save_layout.py \
  apps/cmdb/tests/test_model_layout.py \
  apps/cmdb/tests/test_collect_task_data_permission.py \
  apps/cmdb/tests/test_get_cmdb_module_data_permission_3662.py \
  --no-cov --reuse-db -q
```

第一次跑相关回归时，采集任务用例连本机 FalkorDB 失败：容器没有配置密码，进程却带了 `.env` 里的 `FALKORDB_REQUIREPASS`。去掉该密码后重跑 `test_collect_task_data_permission.py`，10 passed。其余相关用例第一次已经通过。合计相关回归 294 passed。

原复现脚本仍锁住错误读取：

```bash
pytest /tmp/test_p398_1313_repro.py /tmp/test_p398_1313_edges.py --no-cov --reuse-db -q
```

结果：4 passed。父模块 `model` 和子键 `host` 仍会被解释成组织全权限。修复后的汇总结果由 `test_saved_classification_rules_drive_fixed_model_permission_map` 锁住。

### 3.1 和测试方案第 3 节的对照

| 方案条目 | 结果 | 证据 |
|---|---|---|
| 3.1 规则读取 | 通过 | 原复现脚本锁住错误读取。`test_saved_classification_rules_drive_fixed_model_permission_map` 证明分类叶子驱动修复后的授权 |
| 3.2 配置矩阵 | 通过 | 点名查看、点名可操作、分类全部查看、分类全部可操作、无模型、无规则、多分类、两规则并集、管理员、审计员 |
| 3.3 模型对象入口 | 通过 | 详情、属性、批量属性、关联、自动关联、复制、属性写入、关联目标无操作权限 |
| 3.4 唯一规则、导出、导入 | 通过 | 仅查看可读不可写。空 `model_ids` 只导出可查看模型。导入缺操作权限整单拒绝 |
| 3.5 字段分组、OpenAPI、LLM | 通过 | 字段分组列表和写入、OpenAPI 服务层列表/详情/分类、LLM 列表/详情/属性 |
| 3.6 菜单交叉 | 通过 | 无数据授权只见默认组织模型。有操作授权无编辑菜单被菜单拒绝。无查看菜单不能拉列表。选择器不按配置人点名裁剪 |
| 3.7 组织、子组织、隐藏模型 | 通过 | 子组织开关、普通用户 `include_hidden`、超管 `include_hidden`、默认组织可看不可改 |
| 3.8 规则变更和目录变更 | 通过 | 改等级、改成无模型、解绑、后增模型、改分类、删除点名模型、复制规则 |
| 3.9 页面消费接口 | 部分 | 列表接口已按授权过滤。页面未打开 |
| 3.10 回归 | 通过 | 实例视图、采集任务权限、选择器、模型布局。`p398_1311` 未修 |

## 4. 真实场景

脚本在独立库 `p3981313_live` 和本机 `cmdb_graph` 上创建临时组织、用户、规则和模型，跑完后删除。内置 251 个模型没有改组织。

当前组织是临时组织。默认组织仍是 `1`。点名模型 `p398mhosta`、同分类 `p398mhostb`、其他分类 `p398mcustom` 都挂在临时组织上。`p398mpublic` 挂在默认组织上。

| 编号 | 账号和授权 | 实际结果 |
|---|---|---|
| 4.1.1 | `p398_view`，`host_manage` 点名 `p398mhosta` 仅查看，`k8s` 无模型 | 列表含 `p398mhosta` 和 `p398mpublic`，行权限都是查看。不含 `p398mhostb`、`p398mcustom`、`p398mother` |
| 4.1.2-3 | 同上 | `p398mhosta` 详情 200，唯一规则可读。编辑 403，唯一规则写入 403。`p398mhostb` 和 `p398mcustom` 详情 403 |
| 4.1.4 | `p398_operate`，点名 `p398mhosta` 可操作 | 可改 `p398mhosta`，改 `p398mhostb` 返回 403 |
| 4.1.4b | 把 `p398_view` 的规则改成可操作 | 再次编辑 `p398mhosta` 返回 200 |
| 4.1.5 | `p398_all`，`host_manage` 全部模型可操作 | 列表含 `p398mhosta`、`p398mhostb`。可改 `p398mhostb`。`p398mcustom` 详情 403 |
| 4.1.6 | `p398_none`，全部分类无模型 | 临时模型里只剩 `p398mpublic`。`p398mhosta` 详情 403 |
| 4.1.7 | `p398_norule`，无 CMDB 数据规则 | 列表含当前组织的 `p398mhosta`、`p398mhostb`、`p398mcustom`，不含其他组织模型 |
| 4.3.2 | `p398_admin`，`cmdb--module_admin` | 列表回到当前组织范围 |
| 4.3.3 | `p398_auditor`，`cmdb--module_auditor` | 能看当前组织模型，编辑 403 |
| 4.4.6 | `p398_view` 导出和导入 | 空选择导出含 `host`、`p398mhosta`、`p398mpublic`，不含 `p398mhostb`。点名导出 `p398mcustom` 返回 403。导入 403 |
| 4.4.8 | `p398_inst`，无模型授权，有 `asset_info-View` | `POST` 实例搜索 `p398mhosta` 返回 200，没有先做模型查看检查 |
| 4.5.2 | `p398_child`，当前组织全部模型，用户同时属于子组织 | 未开子组织时没有 `p398mchild`。打开后出现 |
| 4.5.3 | `p398_view` | 当前组织列表没有 `p398mother`。切到其他组织后也看不到该模型 |
| 4.6.1-2 | 后增 `p398mlater` 到 `host_manage` | 全部模型用户能看到。点名用户看不到 |
| 4.7.1 | 配置人 `p398_view` 打开选择器 | `host_manage` 下同时列出 `p398mhosta` 和 `p398mhostb` |
| 4.8.2 | 进程内 LLM handler，身份同 `p398_view` | 列表含 `p398mhosta` 和 `p398mpublic`，不含 `p398mhostb`。`p398mcustom` 详情拒绝 |
| cleanup | 删除临时模型 | 图库中 `p398m*` 模型数为 0 |

导出文件里出现内置 `host`，因为它挂在默认组织上，公共查看会放行。这与规格一致。

### 4.1 未跑项

这些条目没有页面或完整网关环境，不记为通过。

| 编号 | 未跑原因 |
|---|---|
| 4.1 页面登录后的模型管理页、按钮状态、地址栏直达 | 8011 未启动。3000 是主工作区前端，没有接到本修复分支 |
| 4.3.1 超管页面上看隐藏模型 | 同上。自动化已覆盖超管 `include_hidden=true` |
| 4.4.1-3 资产页左侧树、总览下拉、模型管理卡片 | 页面未打开。这三处都消费 `GET /cmdb/api/model/`，该接口已在真实图库场景核对 |
| 4.4.4-5 字段分组页、唯一规则页按钮 | 页面未打开。对应接口已在自动化和真实场景核对 |
| 4.4.7 可操作分类用户的页面导出 | 页面未打开。自动化覆盖分类全部可操作的导出范围 |
| 4.4.9 只有模型查看、没有实例授权的页面路径 | 页面未打开 |
| 4.5.1 同一用户在两个组织间切换页面 | 真实场景只验证了切到其他组织后的列表接口 |
| 4.6.3 把已授权模型改到另一分类后的页面刷新 | 自动化覆盖改分类后的授权。真实图库未改内置模型分类 |
| 4.8.1 OpenAPI 网关 HTTP | 网关进程未起。OpenAPI 服务层自动化已按同一份授权断言，未授权模型返回不存在 |
| 4.8.3 LLM 在 `host` 下创建实例 | 未准备实例写入现场。创建入口仍走模型操作或实例操作判断 |
| 客户现场 | 无客户环境 |

## 5. 通过标准

- 第 3 节自动化已通过。
- 第 4 节已跑场景的列表、详情、编辑结果一致。
- 配置矩阵里的叶子形态都有自动化结果。
- 默认组织查看、管理员口径、实例列表和选择器没有回归。
- `p398_1311` 单独列出，不记为本单失败。
- 页面、OpenAPI 网关 HTTP、LLM 创建实例和客户现场未跑，不记为通过。
