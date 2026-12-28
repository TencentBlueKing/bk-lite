# CMDB 采集任务数据权限测试报告

对应规格：`specs/changes/cmdb-collect-task-data-permission/spec.md`。
对应测试方案：`specs/changes/cmdb-collect-task-data-permission/test-plan.md`。

代码基线是上游 master `43aa26dae0c157c7fddbcad52929318b30a9103f`。本单改动仍在 worktree 未提交。
真实环境后端是 `127.0.0.1:8015`，前端是 `127.0.0.1:3003`。后端用 `IS_LOCAL_RPC=1` 启动，避免共享 NATS 命名空间里另一份旧选择器语义干扰。前端 `next dev` 在本 worktree 会卡住，页面测试走生产构建后的 `next start`。

## 1. 结论

权限目录、选择器、列表、详情、操作、旧规则兼容和扫描隔离，在单元测试、现网接口和页面上与规格一致。
点名仅查看只能看见 Docker A，不能改、不能启停、不能立即执行。点名可操作可以执行这些动作。Docker 全部任务不会带出 Nginx。旧 `task.host` 点名不会带出物理服务器 SSH。无规则用户仍看到当前组织 30 条任务。

现网接口矩阵 45/45 通过。相邻清理 13/13 通过。页面 11 个场景都走过。
新建在权限上放行后，现网仍可能因为外部资源同步失败返回 500。立即采集权限放行后，节点下发失败属于环境问题。

## 2. 命令和计数

后端相关套件：

```bash
cd server && DB_ENGINE=postgresql uv run pytest \
  apps/cmdb/tests/test_collect_task_data_permission.py \
  apps/cmdb/tests/test_cmdb_module_list_language.py \
  apps/cmdb/tests/test_cmdb_module_data_service.py \
  apps/cmdb/tests/test_collect_tool_system_task_isolation.py \
  apps/cmdb/tests/test_collect_views_actions.py \
  apps/cmdb/tests/test_display_field_handler.py \
  apps/cmdb/tests/test_k8s_setup_tolerations_scope.py \
  apps/cmdb/tests/test_scan_views.py \
  apps/system_mgmt/tests/test_data_permission_grants.py \
  apps/system_mgmt/tests/test_cmdb_catalog_language.py \
  --no-cov -q --tb=short
```

结果：121 passed，0 failed，124.95s。

前端权限目录和授权编辑：

```bash
cd web && pnpm exec vitest run \
  src/app/system-manager/utils/__tests__/permissionCatalog.test.ts \
  src/app/system-manager/utils/__tests__/ruleRange.test.ts \
  src/app/system-manager/utils/__tests__/grantEditor.test.ts \
  src/app/system-manager/components/application/permission/__tests__/typePickerModal.test.tsx
```

结果：44 passed，0 failed。

前端类型检查：`cd web && pnpm type-check`，退出码 0。
前端 lint：`cd web && pnpm lint`，0 errors，107 warnings。这些 warning 是仓库里原有的未使用变量和 eslint-disable，本单没有新增 error。

现网接口：`python3 /tmp/p3981315_live_api.py`，45 passed，0 failed。结果写在 `/tmp/p3981315_live_api.json`。
相邻清理：`/tmp/p3981315_live_adjacent.json`，13 passed，0 failed。

页面地址：

- 登录 `/auth/signin`
- 数据权限 `/system-manager/application/manage/data`
- 采集 `/cmdb/assetManage/autoDiscovery/collection`
- 扫描 `/cmdb/assetManage/autoDiscovery/scan`
- 资产 `/cmdb/assetData`

## 3. 测试方案第 3 节

### 3.1 目录和选择器

| 用例 | 结果 | 证据 |
|---|---|---|
| 目录分组和叶子与采集树一致，Docker 在容器下 | 通过 | 单元 `test_catalog_matches_collect_tree_and_picker_filters_by_collect_object`。现网 `catalog_runtime_tree` 含容器、K8S、Docker、虚拟化、vCenter，插件类型标签为空。页面场景 1 同样看到容器 / Docker，搜索「中间件采集」为暂无数据。 |
| 英文目录随采集树翻译 | 通过 | `test_cmdb_module_list_uses_requested_language_for_builtin_and_custom_names` 断言英文任务分组不再是 `K8S采集`。 |
| 实例和模型目录语言测试 | 通过 | 同一语言测试继续断言模型和实例显示名。 |
| Docker 选择器不含 Nginx | 通过 | 现网 Docker 选择器 ID 为 60、66。Nginx 选择器只有 43。 |
| IPMI 选择器不含 SSH；空协议按 IPMI | 通过 | 现网 IPMI 为 62，Redfish 为空。单元覆盖 IPMI 与 Redfish 互斥。 |
| IP 发现选择器使用 `ip_discovery` | 通过 | 现网选择器 ID 45。 |
| 自定义脚本选择器、改写 `task_type` 仍按插件主键、目录带组织 | 通过 | 现网自定义脚本选择器 ID 27。单元覆盖自定义叶子和主机选择器互斥。目录请求带 `group_id`。 |
| 空采集分组不能当叶子 | 通过 | 前端 `does not treat an empty collect-task group as a selectable leaf`。 |
| 范围摘要显示采集对象名 | 通过 | `ruleRange.test.ts` 期望 `采集任务 · 主机 · 可操作·1`。 |
| 不可见任务和系统任务不在选择器 | 通过 | 单元主机选择器排除 hidden / system。现网主机选择器只有 42。 |
| 其他组织任务不在当前组织选择器 | 通过 | 单元排除其他组织。现网无规则列表 `has_other=false`。 |

### 3.2 新规则读取

| 用例 | 结果 | 证据 |
|---|---|---|
| 点名 Docker A 仅查看，列表只有 A | 通过 | 现网 `view_list_only_docker_a`，ID `[66]`，`permissions=["View"]`。页面场景 2 任务总数 1。 |
| A 可看详情，B 详情拒绝 | 通过 | A 详情 200。B 详情 404，文案 `No CollectModels matches the given query.` |
| A 的编辑、删除、启停、执行、立即执行、接入检查拒绝 | 通过 | 现网这些动作均为 403，文案 `您没有执行该操作的权限。` |
| A 改成可操作后动作通过 | 通过 | 现网列表 `permissions=["View","Operate"]`。`set_enabled` 200。`collect_now` 200。`collect_run` 200。 |
| Docker 全部可操作，Nginx 不可见 | 通过 | 现网 Docker 列表 `[60,66]`，Nginx 页为空。页面场景 4 相同。 |
| 全部仅查看与点名可操作取并集 | 通过 | 单元混合授权后 A 含 Operate，启停 200。现网双规则用户 `union_view_and_operate` 得到 View+Operate。 |
| 无任务标记不产生组织全权限；有规则无授权则列表为空 | 通过 | 现网空规则用户列表 `[]`。 |
| 无规则用户和管理员仍返回当前组织可见任务 | 通过 | 现网两者都是 30 条，不含其他组织任务和系统任务。 |
| 其他组织任务不出现 | 通过 | 无规则列表 `has_other=false`。单元同样排除 `other_k`。 |

### 3.3 旧规则

| 用例 | 结果 | 证据 |
|---|---|---|
| `task.host` 点名主机 F，SSH 不出现 | 通过 | 现网 legacy 用户列表只有 42。页面主机只有 `链路验证-host`，SSH 页暂无数据。 |
| 旧的全部主机采集覆盖主机和 SSH，不覆盖 Docker | 通过 | 单元 `test_legacy_host_rule_and_projection`。现网未单独准备「全部主机」账号。 |
| 旧点名与新叶子同时存在时取较高权限 | 通过 | 同一单元用例。 |
| 未保存旧键仍可读；保存后合并进新叶子 | 通过 | 单元 middleware / k8s 投影和保存。现网打开规则时 serializer 投影到叶子。保存规则 5 后旧键 `host` 消失，叶子仍是任务 42。 |
| `task.host` 与 `task.host_manage.host` 同时存在时新叶子仍生效 | 通过 | 单元混合规则。 |
| 删除点名任务后旧键和新叶子都去掉该 ID | 通过 | 单元清理。现网相邻用例删除任务 72 后规则 2 只剩 66。页面场景 10 删除临时任务 74 后同样只剩 66。 |
| 打开旧主机、中间件、K8S 规则时投影到对应叶子 | 通过 | 现网 `open_legacy_host_projects_to_leaf`、`open_legacy_middleware_projects_docker`、`open_legacy_k8s_projects_cluster_all`。页面场景 9 打开旧主机规则看到 `host_链路验证-host`。 |
| 打开后保存，原点名任务仍可见 | 通过 | 现网保存规则 5 后 legacy 用户仍只看见 42。页面保存后提示更新成功，再打开仍是同一点名任务。 |
| 未再保存的旧规则按旧键生效 | 通过 | 单元在保存前按旧键过滤。现网规则 7、8 后来已经保存成新叶子，未保存读取以单元为准。 |

### 3.4 动作和入口

| 用例 | 结果 | 证据 |
|---|---|---|
| 列表、详情、信息、任务状态、任务概览、采集任务名称 | 通过 | 现网点名仅查看：名称只有 66，概览 total=1，A 的 info 200，B 的 info 404。 |
| 更新、部分更新、删除、启停、执行、立即执行、接入检查 | 通过 | 现网点名仅查看全部 403。可操作 `set_enabled` / `collect_now` / `collect_run` 通过。 |
| 立即执行结果 | 通过 | 相邻现网：仅查看 `collect_run` 403，可操作 A 为 200，B 为 404。 |
| 未知设备写入、未知 OID 映射 | 部分 | 代码把这两个动作列入 Operate 校验。本轮没有对现网点名用户单独打这两条接口。 |
| 带任务 ID 的云区域刷新、PC 连接测试 | 未跑现网 | 采集视图仍走任务对象权限。本轮没有现网请求。 |
| 数据调和候选 | 通过 | 现网点名仅查看候选不含 60。返回列表为空。 |
| 采集调试工具凭据恢复 | 通过 | 无规则用户预填 IPMI 200。点名仅查看用户 403，文案 `抱歉！您没有访问该采集任务的权限`。 |
| K8s 容忍配置回写 | 通过 | 单元 `test_k8s_tolerations_require_operate_grant`。仅查看不改参数。 |
| 扫描命中生成采集任务 | 部分 | 新建接口已验证：点名用户 403。扫描命中生成这条页面路径本轮没有单独走。 |
| 点名不能新建；对象全部可操作可以新建 | 通过 | 现网点名新建 403，文案 `您没有新建该采集任务的权限！`。全部可操作新建写出任务 75，随后列表出现 60、66、75，再由管理员删除。页面场景 11 相同。 |
| 菜单没有新增权限时仍拒绝新建 | 未跑 | 本轮账号都带 CMDB 管理角色。 |

### 3.5 按钮字段

| 用例 | 结果 | 证据 |
|---|---|---|
| 列表返回查看或可操作，采集页读取该字段 | 通过 | 现网点名仅查看 `permissions=["View"]`，可操作含 Operate。页面读取 `record.permissions ?? []`。 |
| 字段缺失时不再默认成可操作 | 通过 | 采集页传入空数组。`PermissionWrapper` 在缺少 Operate 时禁用子节点。 |
| 仅查看按钮不可用，可操作可用 | 通过 | 页面场景 2：立即采集、测试、编辑、复制、删除、采集开关为 `pointer-events: none`、`opacity: 0.5`。详情里的查看立即采集进度和同步同样禁用。场景 3 可操作按钮可点。重建后可操作详情按钮 `pointer-events: auto`、`opacity: 1`。 |
| 仅查看提交未知设备映射或写入，接口拒绝 | 部分 | 接口层要求 Operate。本轮没有现网提交。 |

### 3.6 相邻业务

| 用例 | 结果 | 证据 |
|---|---|---|
| 扫描列表不被采集任务点名过滤 | 通过 | 现网点名仅查看扫描列表 ID `[1,2]`，详情 200。页面场景 6 看到组织任务 `aa`、`1111`。 |
| 实例选择器和模型目录保持现有断言 | 通过 | 模型选择器语言测试、目录语言测试通过。 |
| 通用规则计算对非采集任务嵌套字典仍按原语义 | 通过 | 单元断言 `process_rule_data({"k8s": {"docker": []}})[0] == ["View", "Operate"]`。`test_data_permission_grants.py` 通过。 |
| 配置文件回调按任务 ID 写入 | 通过 | `test_config_file_receive_result_cannot_mutate_node_mgmt_system_task` 通过。未使用的 `filter_queryset_by_task_permission` 仍未启用。 |
| 采集进度回调按任务 ID 写入 | 未单独复测 | 规格把回调划在执行链，本单不改查询条件。 |
| 节点管理同步系统任务不出现在普通列表和选择器 | 通过 | 现网无规则列表 `has_system=false`。系统任务隔离测试通过。 |
| 凭据引用计数不按当前用户缩小 | 通过 | `cmdb_count_credential_refs` 没有 user 参数。现网任务凭据是 `credential_id`，vault 引用行数为 0，函数对抽查 ID 返回 0。计数口径仍按凭据 ID，不读当前用户。 |
| 作业按任务组织解析范围 | 未单独复测 | 规格写明作业不读采集任务点名规则。本轮没有跑作业执行。 |
| 采集页概览只统计授权任务；仪表盘覆盖率仍按组织 | 通过 | 点名仅查看概览 total=1，管理员 total=30。`get_cmdb_statistics` 对 admin、view、norule 都返回 `model_count=273`、`instance_count=1437`、`collected_instance_count=8`、`collect_coverage_rate=0.6`。 |
| 自定义插件列表和引用计数不按点名缩小 | 通过 | 现网点名仅查看与管理员插件 ID 和引用计数相同。 |

## 4. 真实页面场景

账号都在组织 Default。点名规则人物使用 `p3981315_*`。管理员使用现网管理员账号。

### 场景 1 权限目录

管理员打开添加授权，资源类型选采集任务。树里有容器 / K8S / Docker，以及虚拟化 / vCenter / Hyper-V。搜索「中间件采集」为暂无数据。目录接口 200。截图 `p398-catalog-container-docker.png`、`p398-catalog-no-middleware-collect.png`。

### 场景 2 点名仅查看

规则 2 为 Docker 点名任务 66、仅查看。`p3981315_view` 打开 Docker 列表只有 `p3981315-Docker-A`，概览任务总数 1。列表操作按钮禁用，详情可打开。直接访问 `taskId=60` 时详情接口 404，页面提示 `No CollectModels matches the given query.`。重建后详情抽屉的查看立即采集进度和同步为禁用态。截图 `p398-view-docker-a-buttons.png`、`p398-view-docker-b-denied.png`、`p398-view-detail-buttons-disabled.png`。

程序化点击被禁用的同步按钮仍可能发出请求，接口返回 403。真实指针点击被 `PermissionWrapper` 拦住。

### 场景 3 点名可操作

规则 3 为 Docker 点名任务 66、可操作。列表只有 A，按钮可点。立即采集接口 200，并进入立即采集页。随后节点下发失败，提示 `指令没有下发到节点`。这是环境执行失败，不是权限拒绝。直接访问 B 详情 404。重建后详情抽屉两个按钮可点。截图 `p398-operate-docker-a-buttons.png`、`p398-operate-collect-now-run.png`、`p398-operate-detail-buttons-enabled.png`。

### 场景 4 Docker 全部、Nginx 不授权

规则 4。Docker 列表出现 A 和 B，概览 2。Nginx 列表暂无数据。截图 `p398-all-docker-list.png`、`p398-all-nginx-empty.png`。

### 场景 5 旧主机点名

规则 5 保存后是 `task.host_manage.host` 点名 42。主机列表只有 `链路验证-host`。SSH 列表暂无数据。管理员 SSH 页能看到 `p3981315-SSH-G`，所以 SSH 为空可以区分授权，而不是环境里本来没有 SSH 任务。主机行还出现过 `node_mgmt_cloudregion.zone_name` 缺列错误，这是环境库表问题。截图 `p398-legacy-host-only.png`、`p398-legacy-ssh-empty.png`。

### 场景 6 扫描页

`p3981315_view` 打开扫描页，仍看到组织任务 `aa`、`1111`。扫描列表接口 200。截图 `p398-view-scan-org.png`。

### 场景 7 资产跳转和插件标识

无规则用户在 Nginx 资产行看到跳转 `链路验证-nginx`，地址含 `plugin=nginx&taskId=43`。IP 发现采集页列出 `链路验证-IP发现`。自定义脚本采集页列出 `nginx-linux-custom`。现网名称接口对 IP 发现返回 `ip_discovery`，对自定义脚本返回 `custom_nginx_linux_scan`。点名仅查看用户的名称接口只有 66。该用户的 Nginx / 主机实例表为空，因为实例授权和采集任务点名授权分开，所以页面上看不到这些行上的跳转名。截图 `p398-norule-nginx-jump.png`。

### 场景 8 无规则用户

`p3981315_norule` 打开 Docker 列表看到 A 和 B，组织可见任务 30 条。截图 `p398-norule-docker-list.png`。

### 场景 9 打开并保存旧规则

打开 `p3981315-legacy` 时，主机叶子显示指定任务 1 条、仅查看，点名任务为 `host_链路验证-host`。保存后提示更新成功，再打开仍是同一任务。打开旧中间件点名规则时，Docker 叶子显示 `p3981315-Docker-A`。截图 `p398-legacy-host-rule.png`、`p398-legacy-host-named-task.png`、`p398-legacy-mw-docker-a.png`。

### 场景 10 删除点名任务

管理员把临时任务 74 写入规则 2。点名仅查看用户随后能看见 66 和 74。管理员删除 74 后，规则 2 只剩 66。再打开授权选择器，只勾选 Docker A。点名用户列表仍只有 66。截图 `p398-rule-after-named-delete.png`。

### 场景 11 新建

点名仅查看用户提交新建，接口 403，页面提示 `您没有新建该采集任务的权限！`，列表仍只有 A。全部可操作且有新增菜单的用户新建 `p3981315-ui-create-all`（任务 73）成功写入，概览变成 3。随后外部资源同步失败，页面提示 `Request failed (500)`。管理员删除 73 后，Docker 列表回到 A 和 B。截图 `p398-view-create-denied.png`、`p398-all-create-500.png`。

## 5. 现网夹具核对

测试结束后复核：

- Docker 任务只剩 66、60，且 66 为启用。
- 规则 2 的 Docker 点名仍是任务 66、仅查看。
- 没有留下 `p3981315-Docker-New-Live`、任务 75，或其他本轮临时任务。
- 点名仅查看列表仍只有 66。无规则用户仍是 30 条。

现网接口矩阵里的可操作启停曾把任务 66 关掉。恢复启用时接口返回 500，详情随后显示已启用。这与新建时的外部资源同步失败是同一类环境问题。

## 6. 未覆盖项

- 含子组织的采集任务点名授权，没有单独账号和现网请求。代码读取 `include_children` cookie，并按展开后的组织汇总。
- 未知 OID 映射、未知设备写入、带任务 ID 的云区域刷新、PC 连接测试，没有现网点名请求。
- 菜单去掉新增权限后的新建拒绝，没有单独账号。
- 扫描命中生成采集任务的页面路径没有单独走。
- 旧的「全部主机采集」只有单元测试，没有现网账号。
- 作业执行、采集进度回调没有本轮复测。
- 英文权限页没有单独打开。英文目录由单元测试覆盖。
- 点名仅查看用户的资产实例表为空，页面上看不到该用户自己的跳转名。名称接口已经证明只返回授权任务。

## 7. 环境限制

- 本 worktree 的 `next dev` 能监听端口，但不返回页面。页面测试使用生产构建。
- 共享 NATS 上还有另一份监听。现网选择器测试依赖 `IS_LOCAL_RPC=1`。
- 新建和启停可能在任务已保存后因外部资源同步失败返回 500。
- 立即采集权限放行后，节点下发失败。
- 主机采集列表出现过 `zone_name` 缺列错误。
- 点名仅查看和无规则用户打开凭据列表会因菜单权限返回 403，这与采集任务点名授权无关。
- 仪表盘 `instance_count` 本轮测到 1437。更早一次同口径测量是 1444。三种账号在同一次测量里数值相同。
