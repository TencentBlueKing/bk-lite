# 网站拨测默认告警：返工规格

状态：已验收。本地模板同步、建组和页面都核对过。

## 需求

- 来源：p398_1271 监控走查；用户要求「连续 3 次拨测都有问题才算有问题」，阈值要贴近公网站点的真实使用。
- 已建成的策略组不改配方。
- 只内置采集得到的指标。网站插件不采集证书剩余天数，所以不做证书到期告警。

## 已提交方案的审核

`cc4f4205a7` 下面几项保留不动：

- 拨测连续失败：`http_response_result_code != 0`，严重。
- 响应时间：警告 `> 3` 秒，错误 `> 4` 秒，不设严重。Telegraf 默认超时 5 秒，超时不产生响应时间，记为拨测失败（`result_code=4`），由失败规则告警。
- 状态码：`>= 400`，严重。
- 三条都是：汇聚 1 分钟、`last_over_time`、连续 3 个周期、检测频率 1 分钟、按 `instance_id, agent_id` 分节点判断。
- `recipe_fields_from_template` 会带上 `trigger_count`。

需要返工的问题：

1. **间隔大于 60 秒时，一次失败就会告警（本机 VictoriaMetrics 实测）。** 子查询会沿用上一个样本补齐空窗口。
   - 间隔 300 秒、只有一次失败时，最近 3 个 1 分钟窗口依次是 `4, 4, 4`，会告警。
   - 间隔 60 秒、同样只有一次失败时，是 `4, 0, 0`，不告警。
   - 策略组不知道实例的拨测间隔，固定窗口做不到和间隔无关。竞品也一样：阿里云把告警周期和任务频率绑在一起，腾讯云的示例写明「按 1 分钟频率，频率不同请调整」。这次做法是明确写出「按 60 秒设计」，并告诉用户改间隔时要同步改哪一项。
2. **改名会让升级环境里的旧规则删不掉。** 内置模板的身份是名字。「拨测成功率过低」改成「拨测连续失败」后，同步会删掉旧模板行，已建组里的规则变成没有来源模板的孤儿。`set_templates` 只移除有来源模板的规则，测试 `test_set_templates_removes_unchecked_and_keeps_orphan` 也锁定了这一点，所以用户在「调整规则」里取消勾选删不掉它。
3. **自动恢复次数在策略组路径被丢掉，和之前丢触发次数是同一类问题。** 模板里写的 `recovery_condition`，批量创建单策略时会用，下发到策略组时不会。
4. **测试只是在重复 JSON 内容。** `test_website_probe_templates_use_three_consecutive_one_minute_windows` 没有经过同步和下发，不能证明新建的组真的是这套配置。

## 返工方案

### F1：内置模板身份不变

在 `server/apps/monitor/support-files/plugins/Telegraf/web/web/policy.json` 的「拨测连续失败」模板上加 `"key": "拨测成功率过低"`，放在 `name` 前面。这样 `build_builtin_key` 算出的 key 和旧模板一致，同步时原地更新这一行（名称和配置变新的），不删除。

已建组里的规则还挂着这个模板，配方不变。用户在「调整规则」里取消勾选再勾选，就能按新配方重建。另外两条模板的名字没变，不需要处理。

### F2：自动恢复次数随模板下发

`PolicyService.recipe_fields_from_template` 增加 `recovery_condition`，读法和 `trigger_count` 相同：正整数就用，否则用 1，与模型默认值一致。可以把 `_template_trigger_count` 改成按字段名读取的通用辅助函数，供两个字段共用，不要再新增一个重复的函数。

### F3：写明「按 60 秒设计」

- `UI.json` 的 `interval` 字段：
  - `guide_short` 改成：「Telegraf inputs.http_response 采集周期，单位秒，默认 60；过短会高频访问目标站点，建议 ≥30。默认告警按 60 秒判断连续 3 次；间隔改长时，请把对应规则的汇聚周期改成与间隔相同，否则单次失败也可能告警。」
  - `guide_short_en` 按同一意思翻译。
- `policy.json` 三条模板的 `description` 末尾都加一句：「按 60 秒拨测间隔设计；间隔更长时请把汇聚周期改成与间隔相同。」已有的句子不改。
- `guide/zh-Hans.md` 和 `guide/en.md` 的「间隔」表格行补半句：默认告警按 60 秒判断连续 3 次失败，改间隔时要同步改汇聚周期。

### F4：测试改成证明行为

- 删除 `test_policy_templates_aggregation.py` 里的 `test_website_probe_templates_use_three_consecutive_one_minute_windows`。
- 新增 `server/apps/monitor/tests/test_website_probe_default_policy.py`，使用真实数据库：
  - 准备 `MonitorObject(name="Website")`、`MonitorPlugin(name="Website")` 和关联，以及四个指标（`http_response_result_code` 枚举、`http_response_response_time` 单位 s、`http_response_http_response_code`、`http_node_success_rate`），维度都带 `agent_id`。
  - 读取真实的 `policy.json`，调用 `PolicyService.sync_builtin_policy_templates([doc])`，再用 `PolicyGroupService.create_from_templates` 建组。断言三条策略的阈值、`trigger_count=3`、`recovery_condition=1`、汇聚周期和检测频率都是 1 分钟、`group_by=["instance_id","agent_id"]`、算法 `last_over_time` 加对应的分组聚合方式。
  - 升级用例：先用旧文档同步（第一条名为「拨测成功率过低」，指标是 `http_node_success_rate`，阈值 99/98/95，不写周期），建组；再用真实文档同步。断言 `deleted_count == 0`，失败模板的 id 不变且名称已变为「拨测连续失败」，组内这条规则的 `source_template_id` 不变，规则对应策略仍是旧阈值、`trigger_count=1`。
- 扩展 `test_policy_group_service.py::test_group_rule_keeps_template_trigger_count_and_one_minute_period`：模板写 `recovery_condition: 5` 时，组内策略是 5；再加一条用例证明不写时是 1。

## 文件边界

可以改的文件：

- `server/apps/monitor/support-files/plugins/Telegraf/web/web/{policy.json,UI.json,guide/zh-Hans.md,guide/en.md}`
- `server/apps/monitor/services/policy.py`（只改模板配方相关的部分）
- `server/apps/monitor/tests/{test_policy_templates_aggregation.py,test_policy_group_service.py,test_website_probe_default_policy.py}`

不改其他文件，不改本规格，不提交。工作区里还有其他未提交的改动，不要动它们，也不要格式化整个仓库。

## 明确不做

- 已建组不批量改写，也不做迁移。
- 不改策略引擎的窗口和补值语义，不新增指标，不做证书到期告警。
- 用户配置了期望状态码时，状态码不对会让失败规则和状态码规则同时告警，接受。
- 继续分节点判断，不改成「多个节点都失败才告警」。
- 用户把检测频率改成大于 1 分钟时，会漏看部分窗口。这是现有引擎的语义，这次不处理。

## 验收

1. 运行 `cd server && INSTALL_APPS=system_mgmt,console_mgmt,node_mgmt,monitor,log,apm,alerts,rum,cmdb DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/monitor/tests/test_website_probe_default_policy.py apps/monitor/tests/test_policy_group_service.py apps/monitor/tests/test_policy_templates_aggregation.py apps/monitor/tests/test_policy_template_portability.py apps/monitor/tests/test_policy_service_templates.py apps/monitor/tests/test_website_plugin.py --no-cov -q --override-ini='addopts='`，全部通过。其中 vmware 的 `changes` 算法失败是基线问题，与本次无关。
2. 本机：同步网站模板后，失败模板的 key 等于 `build_builtin_key("Website","Website",{"name":"拨测成功率过低"})`。在模板页能看到新描述；在网站接入表单里能看到新的间隔提示；从模板页新建策略组，三条策略的 `recovery_condition=1`、`trigger_count=3`；验收完删掉这个组。`Website默认告警` 保持不变。
