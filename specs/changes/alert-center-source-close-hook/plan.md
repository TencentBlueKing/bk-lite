# 告警中心手动关闭回写监控 / 日志 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Spec: 同目录 `spec.md`。

**Goal:** 告警中心页面关闭时，若 WeOpsX 监控 / 日志对应领域告警仍活跃则在关闭原因弹窗出红字；确定后关中心告警，再经 NATS RPC 系统关闭源侧对应条。OpenAPI 关闭无弹窗，同样回写。

**Architecture:** 过滤去重留在 `apps.alerts`。跨模块只走 `apps.rpc.monitor` / `apps.rpc.log`（NATS request，`IS_LOCAL_RPC=1` 时 AppClient）。监控 / 日志新增查询与关闭 NATS handler，caller=`lite-alerts` + HMAC。关单成功后 `on_commit` 投 Celery（state 队列）回写，失败不回滚中心。前端只打告警中心预览接口。

**Tech Stack:** Django / DRF、Celery、现有 `nats_client` + `RpcClient`、`internal_event_auth`、Next.js 关闭原因弹窗（Ant Design OperateModal）、vitest。

**Pytest 前缀（server）：**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest --no-cov
```

---

## File map

| File | Responsibility |
|---|---|
| `server/apps/core/utils/internal_event_auth.py` | `lite-alerts` caller；查询/关闭 HMAC 字段表 |
| `server/apps/alerts/service/source_targets.py` | 从中心告警收集并去重监控 / 日志外部 ID |
| `server/apps/monitor/services/alert_center_writeback.py` | 监控侧查询活跃 + 系统关闭（不回推中心） |
| `server/apps/log/services/alert_center_writeback.py` | 日志侧查询活跃 + 系统关闭（不回推中心） |
| `server/apps/monitor/nats/monitor.py` + `contracts.py` | NATS handler 注册 |
| `server/apps/log/nats/log.py` | NATS handler 注册 |
| `server/apps/rpc/monitor.py` / `log.py` | RPC 门面 |
| `server/apps/alerts/service/source_close_hook.py` | Celery 任务体：调 RPC，吞失败 |
| `server/apps/alerts/tasks/tasks.py` | `@shared_task` |
| `server/apps/core/celery_runtime/manifest.py` | 路由到 `state` |
| `server/apps/alerts/service/alter_operator.py` | `_close_alert` 提交后投递任务 |
| `server/apps/alerts/views/alert.py` | 预览 action |
| `web/src/app/alarm/api/alarms.ts` | 预览 HTTP |
| `web/src/app/alarm/(pages)/alarms/components/alarmAction.tsx` | 红字 |
| `web/src/app/alarm/locales/{zh,en}.json` | 文案 |
| `docs/qa/核心模块主流程.md` | QA 一句 |

常量（各模块共用语义，不要抽跨 app 公共库；alerts 侧定义自己的）：

- pusher：`lite-monitor` / `lite-log`
- caller：`lite-alerts`
- 关闭原因：`alert_center_manual_close`
- 单次 RPC ID 上限：`100`
- HMAC scope：`monitor.close_alerts_from_alert_center`、`monitor.query_active_alerts_from_alert_center`、`log.close_alerts_from_alert_center`、`log.query_active_alerts_from_alert_center`
- 查询/关闭载荷字段：`alert_ids`；关闭另加 `operator`、`reason`

---

### Task 1: 内部 HMAC 登记 `lite-alerts`

**Files:**
- Modify: `server/apps/core/utils/internal_event_auth.py`
- Test: `server/apps/core/tests/test_internal_event_auth.py`（若无则按现有 test 目录新建；先搜 `test_internal_event_auth`）

- [ ] **Step 1: 写失败测试**

`lite-alerts` 必须能 `sign_internal_event`；未知 caller 仍拒绝。四个新 scope 必须能 `build_internal_event_payload`。

```python
def test_sign_internal_event_accepts_lite_alerts(monkeypatch):
    monkeypatch.setenv("ALERTS_INTERNAL_EVENT_AUTH_LITE_ALERTS_KEY", "k")
    auth = sign_internal_event(
        "monitor.query_active_alerts_from_alert_center",
        {"alert_ids": [1, 2]},
        caller="lite-alerts",
    )
    assert auth["caller"] == "lite-alerts"
    assert verify_internal_event(
        "monitor.query_active_alerts_from_alert_center",
        {"alert_ids": [1, 2]},
        auth,
        caller="lite-alerts",
    )
```

- [ ] **Step 2: 跑测试确认失败**

Run: 上述 pytest 前缀 + 对应测试文件 `-q`
Expected: `lite-alerts` 不在 trusted set，`ValueError`

- [ ] **Step 3: 最小实现**

`TRUSTED_INTERNAL_EVENT_CALLERS` 增加 `lite-alerts`。`AUTH_PAYLOAD_FIELDS` 增加：

```python
"monitor.query_active_alerts_from_alert_center": ("alert_ids",),
"monitor.close_alerts_from_alert_center": ("alert_ids", "operator", "reason"),
"log.query_active_alerts_from_alert_center": ("alert_ids",),
"log.close_alerts_from_alert_center": ("alert_ids", "operator", "reason"),
```

签名/验签时用 `build_internal_event_payload(scope, values)` 的结果，不要签整个 kwargs（与 system_mgmt 写路径一致）。

- [ ] **Step 4: 跑测试确认通过**

- [ ] **Step 5: Commit** `feat(alerts): trust lite-alerts for source close hmac`

---

### Task 2: 中心告警收集去重

**Files:**
- Create: `server/apps/alerts/service/source_targets.py`
- Test: `server/apps/alerts/tests/test_source_targets.py`

- [ ] **Step 1: 写失败测试**

用现有 `Alert` + `Event` + `AlertSource` fixture 风格（参考 `test_recovery_handler.py` 的 `_make_event`）。覆盖：

- 只保留 `lite-monitor` / `lite-log` 且 `action=created` 且 `external_id` 非空
- 同一 `(push_source_id, external_id)` 去重
- Prometheus / 空 ID / 无法 `int()` 的 ID 丢掉
- 返回形状：`{"monitor_ids": [int, ...], "log_ids": [int, ...]}`，顺序稳定（按首次出现）

```python
def test_collect_source_targets_filters_and_dedups(source):
    alert = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    created = _make_event(source, "e1", external_id="11", push_source_id="lite-monitor")
    dup = _make_event(source, "e2", external_id="11", push_source_id="lite-monitor")
    log_evt = _make_event(source, "e3", external_id="22", push_source_id="lite-log")
    prom = _make_event(source, "e4", external_id="33", push_source_id="prometheus")
    bad = _make_event(source, "e5", external_id="x", push_source_id="lite-monitor")
    alert.events.add(created, dup, log_evt, prom, bad)
    assert collect_source_targets(alert) == {"monitor_ids": [11], "log_ids": [22]}
```

`collect_source_targets` 也要能接受 `alert_ids: list[str]` 批量并集（预览用），去重跨告警。

- [ ] **Step 2: 跑测试确认失败**

- [ ] **Step 3: 最小实现**

`collect_source_targets_for_alerts(alert_ids)`：`Event` 经 `alert__alert_id__in` filter，`push_source_id__in`，`action=EventAction.CREATED`，排除空 `external_id`。Python 侧 `int()` 失败 skip。上限不分片，分片留给 RPC 调用方。

- [ ] **Step 4: 跑测试确认通过**

- [ ] **Step 5: Commit** `feat(alerts): collect monitor and log source alert ids`

---

### Task 3: 监控查询 / 系统关闭 + NATS + RPC

**Files:**
- Create: `server/apps/monitor/services/alert_center_writeback.py`
- Modify: `server/apps/monitor/nats/monitor.py`
- Modify: `server/apps/monitor/nats/contracts.py`（加入两个方法名）
- Modify: `server/apps/rpc/monitor.py`
- Test: `server/apps/monitor/tests/test_alert_center_writeback.py`
- Test: `server/apps/rpc/tests/test_monitor_forwarding.py`

- [ ] **Step 1: 写失败测试**

服务层（不走 NATS）：

- `query_active_alert_ids([new, recovered, closed, missing])` → 只返回仍为 `new` 的 ID
- `close_alerts_from_alert_center`：`new` → `closed`；写 `MonitorEvent` CLOSED；`operator`/`reason` 写入；`alert_center_notified` 保持或设为已通知意义下的「不要再推」——实现上 **禁止** 调用 `AlertLifecycleNotifier.notify_alerts`
- 已关闭：`closed_count=0`
- 有 `handlers` 且不是 operator：仍然关闭
- `alert_type=no_data`：删除对应 `PolicyInstanceBaseline`
- `len(alert_ids)>100`：返回 `result=False`，不写库

NATS handler：无 `internal_auth` 或错误 caller → `result=False`，状态不变。合法签名走服务层。

RPC 门面：`Monitor().query_active_alerts_from_alert_center` / `close_alerts_from_alert_center` 把 `params=` 整包转给 `ingest_client.run`，并附 `internal_auth`（在门面内 `sign_internal_event`）。

- [ ] **Step 2: 跑测试确认失败**

- [ ] **Step 3: 最小实现**

`close_alerts_from_alert_center` 复用 `PolicyService._mark_new_alerts_closed` 的锁 + bulk_update 语义，但：

- `notify_scope` 不发
- no_data 在同一事务删 baseline（`policy_id` + `metric_instance_id`）
- 不调用 `ensure_manual_close_allowed`

Handler 签名：`def monitor_query_active_alerts_from_alert_center(params)` / `def monitor_close_alerts_from_alert_center(params)`。`params` 含 `alert_ids`、`internal_auth`，关闭另含 `operator`、`reason`。先 `pop` auth，用 `build_internal_event_payload` 验签，`caller` 必须是 `lite-alerts`。

上限：`if not isinstance(ids, list) or not ids or len(ids) > 100: return {"result": False, "message": "invalid"}`。

- [ ] **Step 4: 跑测试确认通过**（含 `test_nats_monitor_handlers.py` 若有 handler 名清单断言则更新）

- [ ] **Step 5: Commit** `feat(monitor): nats close and query for alert center`

---

### Task 4: 日志查询 / 系统关闭 + NATS + RPC

**Files:**
- Create: `server/apps/log/services/alert_center_writeback.py`
- Modify: `server/apps/log/nats/log.py`
- Modify: `server/apps/rpc/log.py`（`Log` 增加与 monitor 类似的 `ingest_client` 指向 `apps.log.nats.log`，或专用 `alert_client`；不要把写方法塞进 permission 模块）
- Test: `server/apps/log/tests/test_alert_center_writeback.py`
- Test: `server/apps/rpc/tests/test_log_forwarding.py`（若无，按 monitor forwarding 测试风格新建只覆盖这两个方法）

- [ ] **Step 1: 写失败测试**

与 Task 3 对称。活跃 = `status == AlertConstants.STATUS_NEW`（`closed` / `recovered` 都不活跃，因此预览红字不会误伤已恢复）。关闭：只 `update` `new` → `closed`，`record_closed_events`，**不**调用 `deliver_log_alert_lifecycle`。不调用 `ensure_manual_close_allowed`。超 100 拒绝整批。

- [ ] **Step 2: 跑测试确认失败**

- [ ] **Step 3: 最小实现**

从 `AlertViewSet._close_alert` 抽出系统关闭路径：无处理人校验、无 NATS 回推。NATS 方法名：`log_query_active_alerts_from_alert_center`、`log_close_alerts_from_alert_center`。HMAC 与 monitor 相同模式。

- [ ] **Step 4: 跑测试确认通过**

- [ ] **Step 5: Commit** `feat(log): nats close and query for alert center`

---

### Task 5: Celery 钩子挂到人工关闭

**Files:**
- Create: `server/apps/alerts/service/source_close_hook.py`
- Modify: `server/apps/alerts/tasks/tasks.py`
- Modify: `server/apps/core/celery_runtime/manifest.py`
- Modify: `server/apps/alerts/service/alter_operator.py`
- Test: `server/apps/alerts/tests/test_source_close_hook.py`
- Test: `server/apps/alerts/tests/test_alert_operator.py`

- [ ] **Step 1: 写失败测试**

钩子：`close_source_alerts(alert_id, operator)` mock `Monitor` / `Log`：

- 无目标：0 次 RPC
- 有 2 个 monitor ID：一次 `close_alerts_from_alert_center`，`alert_ids` 去重后的 list，`reason="alert_center_manual_close"`
- 101 个 ID：两次调用（100 + 1）
- RPC 抛错：不抛给调用方
- RPC `result=False`：不抛

Operator：

- `_close_alert` 成功后，在 `django_capture_on_commit_callbacks(execute=True)` 下，`close_source_alerts_from_alert_center.delay` 被调用，参数为 `(alert_id, user)`
- `api_close=True` 同样投递
- `close_alert_from_itsm` **不**投递
- 关闭失败（错状态）不投递

用 `mock.patch("apps.alerts.tasks.tasks.close_source_alerts_from_alert_center.delay")`。

- [ ] **Step 2: 跑测试确认失败**

- [ ] **Step 3: 最小实现**

`tasks.py`：

```python
@shared_task(autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 3})
def close_source_alerts_from_alert_center(alert_id, operator):
    from apps.alerts.service.source_close_hook import close_source_alerts
    close_source_alerts(alert_id, operator)
```

`manifest.py` 增加：`"apps.alerts.tasks.tasks.close_source_alerts_from_alert_center": "state"`。

`source_close_hook.close_source_alerts`：读目标 → 分片 → `Monitor(is_local_client=False)` / `Log(...)` 调关闭。`except Exception`：`logger.exception` 带 `alert_id`、`failed_stage`、`error_type`，然后吞掉（Celery `autoretry_for` 会重试；若要「有限重试后不再炸」，让 `close_source_alerts` 不抛，重试只覆盖任务调度层尚未执行完的瞬时错误——**选定：RPC 失败在 hook 内吞掉，任务成功结束，不靠 Celery 重试打爆。** 去掉 `autoretry_for`，`max_retries=0`。符合 spec「有限次重试」的下限：0 次自动重试 + handler 幂等。若投递 delay 本身失败，关单已经成功。）

`_close_alert` 在现有 `ActionEngine.dispatch_async` 的 `on_commit` 旁再加一条：

```python
transaction.on_commit(
    lambda aid=alert.alert_id, user=self.user: close_source_alerts_from_alert_center.delay(aid, user)
)
```

不要改 `_set_alert_closed` / `close_alert_from_itsm`。

- [ ] **Step 4: 跑测试确认通过**

- [ ] **Step 5: Commit** `feat(alerts): write back monitor log alerts after manual close`

---

### Task 6: 关闭预览 HTTP API

**Files:**
- Modify: `server/apps/alerts/views/alert.py`
- Test: `server/apps/alerts/tests/test_source_close_preview.py`

- [ ] **Step 1: 写失败测试**

`POST /alerts/api/alerts/source_close_preview/`，body `{"alert_id": ["A1"]}`（与 operator 一样用列表，兼容单条）。

- 无权限告警 ID 不参与（沿用 `_get_accessible_alert_queryset`）
- mock 监控/日志 query RPC：返回仍 `new` 的 ID → `{"monitor_active": true, "log_active": false}`
- query RPC 抛错或 `result=False`：该中心视为无活跃，`monitor_active/log_active` 为 false
- 需要 `Alarms-Edit`

用 DRF APIClient + 登录用户，参考现有 alert view 测试。

- [ ] **Step 2: 跑测试确认失败**

- [ ] **Step 3: 最小实现**

`AlertModelViewSet` 新 action：

```python
@HasPermission("Alarms-Edit")
@action(methods=["post"], detail=False, url_path="source_close_preview")
def source_close_preview(self, request, *args, **kwargs):
    ...
    return WebUtils.response_success({"monitor_active": bool, "log_active": bool})
```

实现：可见 ID 过滤 → `collect_source_targets_for_alerts` → 分片 query RPC。不要在预览里关单。

- [ ] **Step 4: 跑测试确认通过**

- [ ] **Step 5: Commit** `feat(alerts): preview active monitor log alerts before close`

---

### Task 7: 关闭原因弹窗红字

**Files:**
- Modify: `web/src/app/alarm/api/alarms.ts`
- Modify: `web/src/app/alarm/(pages)/alarms/components/alarmAction.tsx`
- Modify: `web/src/app/alarm/locales/zh.json`
- Modify: `web/src/app/alarm/locales/en.json`
- Test: `web/src/app/alarm/(pages)/alarms/components/__tests__/alarmAction.closeReason.test.tsx`

- [ ] **Step 1: 写失败测试**

在现有 `closeReason` 测试里增加 `previewSourceClose` mock。打开弹窗必须请求预览 `{ alert_id: ['A1'] }`。

- `monitor_active: true` → 出现「监控中心侧对应的告警尚未关闭或恢复」
- `log_active: true` → 出现「日志中心侧对应的告警尚未关闭」
- 两者 true → 两条都在
- 预览 pending 时点确定：`alertActionOperate` 尚未调用（确定按钮 loading / 预览未完成）
- 预览 reject：无红字，确定仍可关
- `from === 'incident'`：不请求预览、无红字

红字 `role="alert"` 或可查询的文案。颜色用语义 token（`text-[var(--color-error)]` 或现有 danger class），禁止硬编码 `#ff0000`。

- [ ] **Step 2: 跑测试确认失败**

Run:

```bash
cd web && pnpm exec vitest run 'src/app/alarm/(pages)/alarms/components/__tests__/alarmAction.closeReason.test.tsx'
```

- [ ] **Step 3: 最小实现**

`useAlarmApi` 增加：

```ts
const previewSourceClose = async (params: { alert_id: string[] }) =>
  post('/alerts/api/alerts/source_close_preview/', params, { suppressErrorNotification: true });
```

`alarmAction.tsx`：`closeVisible` 变 true 时拉预览；`previewLoading` 并入 `confirmLoading`；红字在原因 label 之上。取消清状态。事故分支不动。

文案 key：`alarms.sourceCloseMonitorWarning` / `alarms.sourceCloseLogWarning`。

- [ ] **Step 4: 跑测试确认通过**

- [ ] **Step 5: Commit** `feat(alarm): warn when source alerts still open on close`

---

### Task 8: QA 与契约句

**Files:**
- Modify: `docs/qa/核心模块主流程.md` 中「告警中心关闭不回写…」句
- Modify: `specs/capabilities/legacy-ard-modules-alerts.md` 若仍写「与 monitor/log 统一收敛待确认」，补一句：人工关闭经 NATS 回写 WeOpsX 监控 / 日志领域告警；外部源不回写

- [ ] **Step 1: 按 spec Further Notes 改 QA 句**

改为：中心页面关闭时，若 WeOpsX 监控 / 日志对应领域告警仍活跃，关闭原因弹窗出红字；确定后回写关闭；外部源不回写、不出红字；条件仍命中可再开。

- [ ] **Step 2: 扫一遍 spec User Stories 1–10，确认每条都有对应测试**

- [ ] **Step 3: Commit** `docs: record alert center source close writeback`

---

## Self-review

| Spec 项 | Task |
|---|---|
| 页面 + OpenAPI 回写 | 5 |
| ITSM / 自动关闭 / 恢复不回写 | 5 |
| 过滤去重 | 2 |
| NATS HMAC、不走 HTTP 改表 | 1, 3, 4 |
| 系统关闭、不回推、no_data baseline | 3, 4 |
| 失败不挡中心 | 5 |
| 弹窗红字、查询失败不出 | 6, 7 |
| 允许下次扫描再开 | 3 baseline 删除 + 不静音 |
| QA 句 | 8 |
| APM/RUM/外部源 | 不出任务（过滤自然排除） |
