# 多副本部署的前置条件与探针

> 本文只描述「把同一个 Server 镜像跑成多个副本」需要满足的条件，不改变默认的单容器
> 部署形态。默认形态（一个容器内 supervisord 拉起全部进程）仍然是一等公民。

## 1. 为什么默认形态不能直接多副本

`support-files/release/startup.sh` 是 release 镜像的 ENTRYPOINT，顺序固定：

```text
migrate → createcachetable → batch_init → supervisord
```

单容器时这是优点：起一个容器就把库建好、把内置数据灌好。
但这个序列放在多副本下有两个问题：

1. **N 个副本会同时 `migrate`**。Django 的迁移没有全局互斥锁，`contenttypes`、
   `auth.permission` 这类表的并发插入存在竞争，滚动发布时日志会看到 duplicate key 或
   迁移记录冲突。
2. **初始化时间被计入副本的就绪时间**。`batch_init` 在新环境可能跑几十秒到几分钟，
   期间副本已经在监听端口，流量会被打到还没初始化完的实例上。

## 2. 两个前置改动

### 2.1 初始化与运行期拆分

设置 `BK_SKIP_INIT=true` 后，容器只做 `collectstatic` 并直接进入 supervisord，
不再执行 `migrate` / `createcachetable` / `batch_init`。默认值 `false`，
单容器部署行为不变。

`collectstatic` 保留在应用容器内：它产出的是本副本容器里的静态文件，属于运行期产物。

对应的部署形态是「一次 init + N 次应用启动」：

```yaml
# 仅示意关键字段，实际按自己的编排工具改写
initContainers:
  - name: bklite-init
    image: <server 镜像>
    command: ["/bin/bash", "-c"]
    args:
      - python3 manage.py migrate &&
        python3 manage.py createcachetable django_cache &&
        python3 manage.py batch_init --apps="$INSTALL_APPS"
    env:
      - name: INSTALL_APPS
        value: ""            # 空 = 全部模块
containers:
  - name: bklite-server
    image: <server 镜像>
    env:
      - name: BK_SKIP_INIT
        value: "true"
```

Kubernetes 的 `initContainers` 会在每个 Pod 启动时各跑一次，因此**只在首次上线或发布
时单独跑一个 Job 更稳妥**；`batch_init` 本身按内容哈希幂等（见
`cmdb-startup-seed-once`），重复执行不会重灌数据。

### 2.2 探针

| 端点 | 语义 | 依赖 | 未就绪返回 |
| --- | --- | --- | --- |
| `GET /healthz` | liveness | 无（不碰数据库） | — |
| `GET /readyz` | readiness | 数据库连接；配置了共享缓存时额外检查缓存读写 | `503` |

两个端点都豁免认证（`login_exempt`），可以直接给负载均衡或 kubelet 调用。

`/healthz` 刻意不检查数据库：数据库故障时如果把所有副本判死，编排系统会重启全部实例，
反而放大故障。`/readyz` 才负责摘流量。

缓存检查只在共享后端（Redis / Memcached / DatabaseCache）下生效。LocMem 与 DummyCache
对应单副本或开发形态，此时缓存不是跨进程状态，不判未就绪。

```yaml
livenessProbe:
  httpGet: { path: /healthz, port: 8000 }
  periodSeconds: 10
  failureThreshold: 3
readinessProbe:
  httpGet: { path: /readyz, port: 8000 }
  periodSeconds: 5
  failureThreshold: 2
```

## 3. 必须设置的环境变量

| 变量 | 多副本取值 | 原因 |
| --- | --- | --- |
| `BK_SKIP_INIT` | `true` | 关闭容器内迁移与初始化 |
| `REDIS_CACHE_URL` | 共享 Redis 地址 | 默认 LocMem 会让会话、权限缓存、限流在各副本间不一致 |
| `CELERY_WORKER_REPLICAS` | 副本数 | 参与总并发预算校验 |
| `CELERY_RUN_BEAT` | 仅一个副本 `true`，其余 `false` | Beat 必须全局唯一；多副本且未显式指定时启动直接报错 |
| `CELERY_TOTAL_CONCURRENCY_LIMIT` | 按库容量设定 | 校验「各池 MAX × 副本数」不超过总预算 |
| `NATS_NUMPROCS` | 按副本数分摊 | NATS 订阅进程总量 = 副本数 × 该值 |

容量口径：

```text
总消费并发 = Σ(每个池的 MAX) × CELERY_WORKER_REPLICAS
总消费并发 <= CELERY_TOTAL_CONCURRENCY_LIMIT
```

## 4. 已经具备的多副本能力

- **NATS RPC**：core 订阅用同名 queue group、JetStream 用 durable name，天然竞争消费。
- **权限缓存**：按代际键设计，多 Server Worker 混合版本有明确的发布/回滚流程，
  见 `docs/operations/api-token-permission-cache-rollout.md`。
- **长连接**：飞书/企微长连接通过 Redis 租约选主，多副本只有一个实际连。
- **初始化幂等**：`batch_init` 的内容哈希与完成标记写在 `cmdb_cmdbrepairstate`。

## 5. 当前仍未解决

- **Beat 没有自动选主**：`CELERY_RUN_BEAT` 是静态指定，跑 Beat 的副本挂了需要人工切换。
- **中间件需外部 HA**：PostgreSQL、Redis、NATS JetStream、MinIO、VictoriaMetrics/Traces
  的主备或集群形态不在本仓库编排内，需按各自的运维方案提供。
- **进程内缓存**：`_translation_cache`、`_instance_status_cache` 一类是进程级字典，
  多副本下存在短时不一致，目前靠 mtime/TTL 自愈。
