# 策略扫描单例锁过期

Status: implemented

## Problem Statement

策略扫描用 `celery_singleton.Singleton` 保证同一条策略同时只有一轮在排队或执行。锁只在任务成功或失败回调里删除。本仓库没有配置 `singleton_lock_expiry`，`PolicyScanSingleton` 也没有任务级 `lock_expiry`。`celery-singleton` 0.3.1 的 Redis 后端在过期时间为空时执行 `SET NX` 且不带 `EX`，键的 TTL 为 -1。worker 被停掉或进程消失时，成功和失败回调都不会跑，这把锁永远留着。之后每次调度都进 `on_duplicate`，只把「被锁跳过」的轮次加一，扫描不再执行。

本地已核对的现场（2026-12-03，策略 177 `walkthrough-多计算`）：

- 策略启用，周期 5 分钟。`last_run_time` 停在 2026-11-17 23:25:22Z，之后没有扫成。
- `last_scan_result=locked`，`locked_since=2026-12-02T07:39:02Z`，`locked_rounds=7`，`last_scan_at=2026-12-02 08:05:00Z`（页面上的 16:05）。
- 对应 `PeriodicTask` 的 `last_run_at` 也停在这一秒。本机没有 Celery 进程。
- 该策略的单例锁仍在，TTL 为 -1。

页面停在「已连续跳过 7 轮」是因为调度停了，不是因为还在计数。锁本身没有过期时间，所以下次调度起来后这条策略仍会一直被跳过。

## Solution

只改策略扫描这一把锁。新锁带 30 分钟过期；已经没有过期时间的旧锁，在下一次被跳过时补上同样的过期时间，不删除。任务结束时只删除自己仍持有的锁。任务真正开始前若发现锁已属于别人，则本轮不扫描。

30 分钟与 `reconcile_ci_context_pending_task` 的 `lock_expiry` 相同。正常扫描有 45 秒的回补软时限，单次时序查询读超时 15 秒；30 分钟留给关键队列上的排队和一轮偏慢的扫描。更短会在任务还排在队列里时放进第二轮。

### 数据与锁

- 锁仍由 `celery_singleton` 生成，键前缀不变，粒度仍是任务名加参数里的策略 id。
- `PolicyScanSingleton.lock_expiry = 30 * 60`。不设置全局 `singleton_lock_expiry`。告警中心补偿任务和日志策略的 Singleton 不动。
- 不给 `scan_policy_task` 加 `time_limit` / `soft_time_limit`。
- 不改 `last_scan_result` 的取值。被锁跳过仍由 `record_scan_locked` 写入；下一次扫成仍由 `success_scan_fields` 清掉 `locked_since` 和 `locked_rounds`。

### 行为

1. 新锁：`aquire_lock` 把 `lock_expiry` 传给后端，Redis 为 `SET key task_id NX EX 1800`。
2. 旧锁补过期：`on_duplicate` 在记被锁跳过之前，对当前策略这把锁看 TTL。
   - TTL 为 -1：执行 `EXPIRE key 1800`，打一条 INFO：`event=policy_scan_lock_expiry_set policy_id=%s`。
   - TTL 大于等于 0：不动。再次 `EXPIRE` 会把排队或正在执行的锁重新拉长。
   - 键不存在（TTL -2）：不动。
   - 读 TTL 或 `EXPIRE` 失败：打一条 WARNING，`event=policy_scan_lock_expiry_failed policy_id=%s error_type=%s`，不带 traceback。然后照常记被锁跳过。调度不因这次补过期失败而中断。
3. 释放：覆盖 `on_success` 和 `on_failure`，不要调用 `Singleton` 的同名方法（它会无条件 `DEL`）。用 Lua 比较后删除：`GET` 等于本次 `task_id` 才 `DEL`。`task_id` 用回调参数，不用 `self.request.id`。`lock_and_run` 在投递失败时走的 `unlock` 保持原样，无条件删除刚占上的键。
4. 开扫前的归属：`request.id` 为空时跳过，直接调用 `scan_policy_task(policy_id)` 的现有测试不连接 Redis。`request.id` 有值时：
   - 锁的值等于本任务 id：继续扫描。
   - 锁的值是别人：不扫描、不写 `last_scan_*`，返回 `{"success": False, "duration": <秒>, "message": "lock lost"}`，INFO：`event=policy_scan_lock_lost policy_id=%s`。Celery 仍会进 `on_success`，比较删除不会删掉别人的锁。
   - 锁已经不在：用本任务 id 再占一次。占到了就扫描；没占到按「锁的值是别人」处理。
5. 类注释改为锁会过期，并说明结束时只释放自己的锁。不再写「不改变 Singleton 的锁语义」。

归属判断放到 `scan_policy_task` 外面的函数里，避免把这个任务的圈复杂度再抬高。

日志只使用上面三个稳定模板和惰性参数。不记锁键、任务 id、Redis 地址或扫描结果正文。

### 残留

锁过期时，已经在执行的那一轮不会中途停。它结束时不会删掉新占上的锁。两轮可能有一小段重叠。30 分钟是用来让正常一轮先结束；不为重叠再加心跳或硬超时。

## 这次不做

- 不启动 Celery beat 或 worker。
- 不手工删除策略 177 的锁，也不调用 `scan_policy_task(177)`。该策略上次扫成在 11 月 17 日，真跑会按回补规则扫历史窗口，可能产生告警。
- 不把策略 177 的 `last_scan_result` 改成扫成。页面上的「被锁跳过」要等下一次真正扫成才消失。
- 不改其他 Singleton 任务。
- 不提交、不推送。工作区里与本改动无关的文件保持原样。

## 验收

实现方用 sqlite 跑测试，不连本机 Redis：

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/monitor/tests/test_policy_scan_record.py --no-cov
```

测试要锁住：

- `scan_policy_task.lock_expiry == 1800`。
- 占锁时传给后端的 `expiry` 是 1800。
- TTL 为 -1 时补 `EXPIRE`，并出现 `policy_scan_lock_expiry_set`。
- TTL 为 900 或 -2 时不调用 `EXPIRE`。
- 补过期抛错时仍写入 `locked`，轮次加一，并有 `policy_scan_lock_expiry_failed`，没有 traceback。
- `on_success` / `on_failure` 在锁值等于本任务 id 时删除，不等于时不删除。
- 开扫时锁属于别人：不改 `last_scan_result`，返回 `lock lost`，并有 `policy_scan_lock_lost`。
- 现有「被锁轮次递增，扫成后清除」仍然通过。

验收方在实现之后，对本机已存在的策略 177 锁调用补过期函数（只补 TTL，不记一轮跳过）：TTL 变为大于 0 且不超过 1800，`locked_rounds` 仍是 7，`last_scan_result` 仍是 `locked`。不删除这把锁，不启动 beat，不跑这次扫描。

## 验收记录（2026-12-03）

`test_policy_scan_record.py` 34 passed。策略 177 的锁键与现场一致，TTL 从 -1 变为 1800，锁仍在；`last_scan_result` 仍是 `locked`，`locked_rounds` 仍是 7。没有启动 beat，没有跑这次扫描。
