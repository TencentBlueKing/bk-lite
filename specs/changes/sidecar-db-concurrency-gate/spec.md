# Sidecar 周期请求并发闸门

Status: implemented

## Problem Statement

页面报 `Authentication service unavailable`（HTTP 503）。这句话只出自
`AuthMiddleware._service_error`：登录认证查库时拿到 `OperationalError` /
`InterfaceError`，例如 PostgreSQL `too many clients already` 或
`remaining connection slots are reserved`。

节点管理的 sidecar 每 30 秒（`ControllerConstants.DEFAULT_UPDATE_INTERVAL`）按顺序发
版本查询、心跳、采集器列表，以及每条配置绑定各一次配置渲染和一次环境变量拉取。
PostgreSQL 未设 `CONN_MAX_AGE`，每个在途请求从首次查库到请求结束都占一个连接。
ETag 让单次请求只需约 6～10ms，但命中 304 后心跳、配置渲染仍会查库，环境变量没有 304。

隔离库实测（`max_connections=100`，普通角色约 97 个可用连接）：

- 919 个节点均匀分布在 30 秒内时，连接峰值约 51，认证正常。
- 90 个心跳同时在途时，认证 6/6 成功。
- 110 个心跳同时在途时，连接峰值 96，14 个心跳建连失败，认证探测 0/6 成功。

所以问题不在单次请求的成本，而在同一时刻在途的数量。客户端
（Graylog collector-sidecar，`services/periodicals.go`）每轮结束后固定睡
`update_interval` 秒、不加抖动。服务端拥堵后一起放行，会让节点在下一轮继续对齐（推断）。

## Solution

在中间件链最外层加一个只对 sidecar 周期接口生效的异步并发闸门：

- 每个 uvicorn worker 进程最多同时放行 N 个 sidecar 请求进入后续中间件和视图。
- 超出的请求在事件循环里排队等待，此时不占线程，也不占数据库连接。
- 排队超过上限时长，直接给该 sidecar 返回 503，不进入业务代码。
- 已放行的请求照常执行到结束，不设执行超时、不中途取消。

四个 sidecar 接口的业务代码、返回内容、ETag、写库动作、节点状态更新全部不改。
可见变化只有：高峰时 sidecar 请求多等几百毫秒；极端拥堵时部分 sidecar 请求得到 503，
下一周期重试。

不引入新组件或第三方库，只用 Python 标准库 `asyncio` 和 Django 4.2 自带的异步中间件能力。

## Implementation Decisions

### 位置与文件

- 新文件：`server/apps/core/middlewares/sidecar_gate_middleware.py`，类名
  `SidecarGateMiddleware`。
- 在 `server/config/components/app.py` 所有 `MIDDLEWARE` 拼装完成之后（包括
  Dameng 前置和 `DEBUG` 前置之后），把它放在最外层：
  `MIDDLEWARE = ("apps.core.middlewares.sidecar_gate_middleware.SidecarGateMiddleware",) + MIDDLEWARE`。
  最终 `MIDDLEWARE[0]` 必须是它。认证、Session 等可能查库的中间件都在它之后，排队请求才不会持有连接。

### 生效范围

只匹配 `request.path` 等于 `/api/v1/node_mgmt/open_api/node`，或以
`/api/v1/node_mgmt/open_api/node/` 开头的请求。前缀按 `server/urls.py` 的
`api/{API_VERSION}/{app}/` 与 `node_mgmt/urls.py` 的 `open_api` 注册拼出，可写成模块常量。
它覆盖 `OpenSidecarViewSet` 的：

- `GET node`（版本查询，每轮第一个请求）
- `GET node/sidecar/collectors`
- `GET node/sidecar/configurations/render/{node_id}/{configuration_id}`
- `GET node/sidecar/env_config/{node_id}/{configuration_id}`
- `PUT node/sidecars/{node_id}`

不覆盖 `download/...`、`installer/...` 和其他所有路径；这些请求不经过任何计数或等待。

### 只声明异步

- 中间件声明 `sync_capable = False`、`async_capable = True`，只提供异步实现。
- 原因：Django `BaseHandler.load_middleware` 从内往外装配。内层已是同步、当前中间件又
  `sync_capable = True` 时，它会被装成同步模式。项目现有中间件里有纯同步的，所以双模写法在
  uvicorn 里会落到同步分支，闸门完全不生效（验收实测：`limit=1`、超时 1ms、50 个并发全部 200）。
  只声明异步后，Django 把闸门装成异步，再把内层同步链整体放进 `sync_to_async` 线程执行。
- 同步栈（如 `django.test.Client`）中，Django 会用 `async_to_sync` 适配闸门。每次调用都在新的
  事件循环里，不会形成跨请求排队，现有同步测试的结果必须不变。

### 配置

在 `server/config/components/app.py` 中，从环境变量读取：

| 设置 | 环境变量 | 默认 | 含义 |
|---|---|---|---|
| `SIDECAR_GATE_CONCURRENCY_PER_WORKER` | 同名 | `5` | 每个 worker 进程同时放行的 sidecar 请求数 |
| `SIDECAR_GATE_QUEUE_TIMEOUT_SECONDS` | 同名 | `10` | 单个请求最长排队秒数，可为小数 |

- 生产默认 `APP_WORKERS=8`，总上限即 5 × 8 = 40。
- `SIDECAR_GATE_CONCURRENCY_PER_WORKER <= 0` 时闸门关闭，全部原样放行，用作免改代码的回滚开关。
- 中间件从 `django.conf.settings` 读这两个值，不在中间件里直接读环境变量。

### 排队与放行

- 每个事件循环一个 `asyncio.Semaphore(limit)`。生产环境每个进程只有一个事件循环；
  测试里可能有多个事件循环，所以按当前运行中的事件循环惰性创建或缓存，避免
  `is bound to a different event loop`。
- 用 `asyncio.timeout(queue_timeout)` 包住 `semaphore.acquire()`。拿到名额后，在
  `try/finally` 中 `await get_response(request)`，`finally` 中 `release()`。
- 以下情况都不得泄漏名额：视图抛异常、排队超时、排队中客户端断开导致任务被取消。
- 依赖 Python 3.12 `asyncio.Semaphore` 的先到先得语义，不另写排队结构。

### 超时响应

排队超时返回
`WebUtils.response_error(error_message="Sidecar request queue timeout", status_code=503)`，
不调用后续中间件和视图。这个 503 不经过 `AuthMiddleware`，所以不会出现
`Authentication service unavailable`。

### 日志

- 使用 `from apps.core.logger import logger`（core 共享 logger）。
- 只在排队超时时记 WARNING，并且每个进程按 60 秒窗口汇总：一个窗口内的第一次超时立即记一条，
  之后同一窗口的超时只计数；下一个窗口的第一次超时再记一条，并带上上个窗口累计的次数。
  模板固定为：
  `"event=sidecar_gate_queue_timeout timed_out=%s window_seconds=%s limit=%s queue_timeout_seconds=%s"`
- 不记录路径、节点 ID、token、请求头或请求体，不带 traceback（超时不是异常失败）。
- 正常放行不记日志。
- 排队超时的 503 不得再由 Django 的 `django.request` 逐条记成 ERROR `Service Unavailable: <path>`
  （项目把它输出到 console，否则每个 503 一行 ERROR，且带渲染路径里的节点 ID，窗口汇总失效）。
  做法：在闸门返回的 503 响应上设 `response._has_been_logged = True`，这是 Django 4.2
  `django.utils.log.log_response` 用来跳过重复记录的标记。只作用于闸门自己的 503，不影响视图返回的响应。

### 不做的事

- 不改 `apps/node_mgmt` 下任何 sidecar 服务或视图逻辑，不改 ETag 规则、心跳写库、配置 304 的绑定校验、环境变量接口。
- 不改 `CONN_MAX_AGE`、`max_connections`、uvicorn 参数、Traefik、部署脚本。
- 不做跨进程全局计数（不引入 Redis 协调）。
- 不对已放行请求设执行超时或取消。
- 不新增依赖。

## Testing Decisions

新增 `server/apps/core/tests/test_sidecar_gate_middleware.py`。异步路径直接构造请求，
`await` 中间件实例；同步路径用 `django.test.Client` 或直接调用。运行命令：

```
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest <paths> --no-cov
```

必须覆盖：

1. **范围**：上面五个 sidecar 路径会被计数；`/api/v1/node_mgmt/open_api/download/...`、
   `/api/v1/node_mgmt/open_api/installer/...`、`/api/v1/node_mgmt/node/...`、
   `/api/v1/system_mgmt/...`、`/api/v1/node_mgmt/open_api/nodex` 不被计数。
   闸门已占满时，这些非 sidecar 请求仍立即完成。
2. **限流**：`limit=2` 时 5 个并发 sidecar 请求，同时在视图内的最大数恰好是 2，5 个全部成功，
   且响应对象就是视图返回的同一对象（状态码、内容、ETag 头不变）。
3. **先到先得**：`limit=1` 时依次排队的 3 个请求按到达顺序进入视图。
4. **超时**：`limit=1`、`queue_timeout` 很小、第一个请求卡住时，第二个请求返回 503，
   JSON 为 `result=false`、`message="Sidecar request queue timeout"`，且视图未被调用。
5. **名额不泄漏**：视图抛异常（异常原样上抛，身份不变）、排队超时、排队中被取消三种情况之后，
   新请求仍能拿到全部 `limit` 个名额。
6. **关闭开关**：`limit<=0` 时任意并发全部直接放行，不排队、不返回 503。
7. **真实装配**：用项目实际的 ASGI 入口（`apps.core.asgi.get_asgi_application()` 或
   `ResponseCleanupASGIHandler`，即经过 `load_middleware(is_async=True)` 的真实中间件栈）构建应用，断言：
   - 最外层 `_middleware_chain` 是协程函数，且其 `__wrapped__` 是 `SidecarGateMiddleware` 实例、协程函数；
   - 通过 ASGI 调用（构造 scope/receive/send），`limit=1` 时让一个 sidecar 请求卡在视图里（patch 视图或服务函数，
     用线程事件阻塞），同时发出的第二个 sidecar 请求在很短的排队超时后收到 503；同一时刻非 sidecar 路径不受影响。
   这条测试必须在回退到双模写法（`sync_capable = True`）时失败。
8. **装配顺序**：在默认配置下导入 settings 后，`settings.MIDDLEWARE[0]` 是该中间件。
   同步栈（`django.test.Client`）调用 sidecar 路径时结果与不加闸门一致。
9. **日志**：同一窗口内多次超时只产生一条 WARNING；推进时间进入下一个窗口后再产生一条，
   `timed_out` 为上个窗口累计数。断言模板与参数分开，并用 `getMessage()` 校验最终文本；
   `exc_info` 为空。在请求路径、token 头、请求体里放唯一哨兵值，断言完整格式化输出里都没有。
   正常放行不产生日志。
   在第 7 条的真实 ASGI 装配测试里，同时断言闸门 503 没有产生任何 `django.request` 日志记录
   ；去掉 `_has_been_logged` 标记时这条断言必须失败。放行请求的响应对象上不得出现该标记。

回归：以下现有测试必须全部通过：

- `server/apps/core/tests/`
- `server/apps/node_mgmt/tests/test_b75_sidecar_service.py`
- `server/apps/node_mgmt/tests/test_sidecar_action_ack_and_default_config.py`
- `server/apps/node_mgmt/tests/test_node_identity_ip.py`
- `server/apps/node_mgmt/tests/test_sidecar_cache_invalidation.py`
- `server/apps/node_mgmt/tests/test_sidecar_request_logging.py`

## Acceptance

由方案负责人在实现完成后执行，实现方不需要做：

1. 复核 diff 只涉及本规格列出的文件，未改 node_mgmt 业务代码，未新增依赖。
2. 重跑上面的单元测试和回归测试。
3. 用隔离 PostgreSQL（`max_connections=100`，不碰开发库）加真实 uvicorn ASGI 进程，
   经 HTTP 打 919 个同时心跳：
   - 闸门开启时，sidecar 角色的连接峰值不超过总上限加少量余量，认证探测全部成功，
     心跳全部返回 304、没有 503；
   - 闸门关闭（`SIDECAR_GATE_CONCURRENCY_PER_WORKER=0`）时，作为对照，应复现连接耗尽。

## Open Items

- 内置 sidecar 1.0.1 客户端的 HTTP 请求超时未确认。服务端排队时长必须短于它，
  否则客户端先放弃，服务端还在白等。
- 生产环境其他连接持有者（Celery、NATS 监听等）的实际占用未知。总上限 40 是按给认证留余量估的，
  需要按生产 `pg_stat_activity` 再定。
- 闸门在视图返回后放行，但数据库连接要等响应发送完成、`request_finished` 时才关闭，
  实际连接峰值会略高于上限，由验收实测确认幅度。

## Evidence

### 第一轮验收（2026-12-09）：不通过

环境：本机原生 PostgreSQL 16（`max_connections=100`，保留 3 个超级用户连接）、本机文件缓存、
uvicorn 8 worker、4 个压测进程（每个节点一条独立连接），919 个节点同时开始一轮完整周期，
共 13767 个请求。

- 双模实现在真实装配下是同步模式，闸门不生效：单 worker、`limit=1`、超时 1ms、50 个并发全部 200；
  Django 装配出的最外层链不是协程函数。
- 闸门关闭（等同线上现状）：连接峰值 96，峰值时 95 个是空闲连接；认证探测 305/439 失败
  （`remaining connection slots are reserved`、`too many clients`）；数千个 500。
- 仓库外原型（只把 `sync_capable` 改为 `False`，其他逻辑不变），默认 `limit=5`×8：
  连接峰值 39，认证探测 412/412 成功，0 个 500；80 个 sidecar 请求（版本 56、心跳 24，占 0.6%）
  排队超过 10 秒收到 503。该机同时运行服务、压测和数据库，整体约 174 rps，503 比例受本机吞吐影响。
- 放行早于连接关闭的间隔：原型峰值 39 未超过上限 40，不需要「放行前先关连接」。

### 第二轮验收（2026-12-09）：通过

代码：仓库实现（纯异步 + 503 带 `_has_been_logged`），未用任何仓库外替换。

- diff 只涉及 `sidecar_gate_middleware.py`、对应测试、`config/components/app.py` 5 行，未改 node_mgmt，未新增依赖。
- 单测：闸门测试 + node_mgmt 回归 + 三个 core 中间件测试 169 passed, 1 skipped；`ruff` 通过。
- 反向验证：改回双模写法时真实装配测试失败（最外层 `__wrapped__` 是 `convert_exception_to_response`）；
  去掉 `_has_been_logged` 时失败（出现 `Service Unavailable: .../sidecar/collectors`）。恢复后通过。
- core 全量与未改动的 HEAD 按测试 ID 比对：改动侧的失败/错误全部在基线中同样出现，无新增。
  错误总数每次运行不同，来自既有 dameng 测试替换 `builtins.__import__` 污染后续 teardown。
- 单 worker、`limit=1`、超时 1ms、50 个并发：1 个 200、49 个 503；日志 1 条窗口 WARNING，
  0 条 `Service Unavailable`。
- 919 节点同时开始的完整一轮（13767 请求，环境同第一轮）：

| | 闸门默认（5×8） | 闸门关闭（`=0`） |
|---|---|---|
| 连接峰值 | 36 | 96 |
| 认证探测 | 241/241 成功 | 206/289 失败 |
| 500 | 0 | 10196（collectors 180、heartbeat 517、render 4827、env 4672） |
| 503 | 0 | 0 |
| 一轮耗时 / p99 | 35.4s / 4.6s | 79.9s / 10.3s |

  闸门开启时日志无 `Service Unavailable`、无 `Internal Server Error`、无排队超时 WARNING。
  第一轮原型出现的 0.6% 排队超时没有复现，推断与当时实施会话同时跑测试抢占 CPU 有关。

### 本地环境冒烟（2026-12-09）

`make -C deploy/local dev-server`（uvicorn 单 worker、HTTPS 8443、本地 Docker Postgres/Redis），进程启动晚于闸门代码最终修改：

- 本地 fusion-collector 的真实 sidecar 每 30 秒心跳成功：节点 `updated_at` 11:09:28 → 11:09:58。
  sidecar 成功请求在访问日志里不可见，因为 `SuppressSuccessfulSidecarAccessLogs` 过滤了状态码 < 400 的记录。
- 以该节点凭证直接请求：版本查询 200；采集器列表首次返回 ETag，带 `If-None-Match` 再请求返回 304；
  20 个并发版本查询全部 200（单 worker 5 个名额，排队后全部放行）。
- 闸门 WARNING 0 条，`Service Unavailable` 0 条。页面接口的 500 来自本地库缺
  `system_mgmt_loginauthbinding.default_group_id` 列和 NATS 无响应方，与闸门无关。

Open Items 中「连接峰值略高于上限」已由实测关闭：两轮峰值 39 和 36，都未超过 40。
客户端 HTTP 超时和生产其他连接持有者两项仍待生产数据确认。

注意：经 colima 端口转发压测会把 hostagent 打挂（launchd 默认 256 文件句柄、ssh 转发扛不住连接频繁新建），
高频压测必须用本机原生 PostgreSQL 和本机缓存。
