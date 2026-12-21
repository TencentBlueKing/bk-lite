# Oracle 监控接入指南

本能力在所选节点运行 Oracle-Exporter，并由 Telegraf 从其本地 `/metrics` 端点拉取指标。

## 前置要求

- 采集节点能够访问 Oracle 数据库主机和实际监听端口。
- 准备专用监控账号；账号需能登录指定 `service_name`，并读取默认指标。RAC、ASM、归档和 Data Guard 相关视图仅在对应开关打开时才需要授权。授权对象使用底层名 `V_$` / `DBA_`，不要授予 `DBA` 或 `SELECT ANY DICTIONARY`。
- 页面要求填写 Oracle `service_name`，不是 SID。
- 在采集节点上准备一个未占用的 exporter 监听端口。该端口与 Oracle 数据库端口是两个独立字段。
- 当前页面不提供 SID、TCPS、Wallet 或自定义连接串字段。

## 接入步骤

1. 由 DBA 准备专用账号。非 CDB、单个 PDB 和 RAC 在采集器实际连接的容器中建用户并授权。物理备库不能在本地建用户或授权，要在与它配对的主库、同一个容器里执行，等重做日志应用到备库后再验收。`GRANT` 的对象是 `V_$` / `DBA_`，不能对同义词 `V$` 授权。将 `<monitor_user>`、`<password>` 换成现场值。不要授予 `DBA` 或 `SELECT ANY DICTIONARY`：

```sql
CREATE USER <monitor_user> IDENTIFIED BY "<password>";
GRANT CREATE SESSION TO <monitor_user>;

-- 默认指标
GRANT SELECT ON V_$INSTANCE TO <monitor_user>;
GRANT SELECT ON V_$SESSION TO <monitor_user>;
GRANT SELECT ON V_$RESOURCE_LIMIT TO <monitor_user>;
GRANT SELECT ON V_$SYSSTAT TO <monitor_user>;
GRANT SELECT ON V_$PROCESS TO <monitor_user>;
GRANT SELECT ON V_$SYSMETRIC TO <monitor_user>;
GRANT SELECT ON V_$WAITCLASSMETRIC TO <monitor_user>;
GRANT SELECT ON V_$SYSTEM_WAIT_CLASS TO <monitor_user>;
GRANT SELECT ON V_$SGA TO <monitor_user>;
GRANT SELECT ON V_$SGASTAT TO <monitor_user>;
GRANT SELECT ON V_$PGASTAT TO <monitor_user>;
GRANT SELECT ON V_$PARAMETER TO <monitor_user>;
GRANT SELECT ON V_$DATAFILE TO <monitor_user>;
GRANT SELECT ON V_$LOG_HISTORY TO <monitor_user>;
GRANT SELECT ON V_$EVENTMETRIC TO <monitor_user>;
GRANT SELECT ON V_$EVENT_NAME TO <monitor_user>;
GRANT SELECT ON V_$LOCKED_OBJECT TO <monitor_user>;
GRANT SELECT ON V_$ASM_DISKGROUP_STAT TO <monitor_user>;
GRANT SELECT ON DBA_TABLESPACE_USAGE_METRICS TO <monitor_user>;
GRANT SELECT ON DBA_TABLESPACES TO <monitor_user>;
GRANT SELECT ON DBA_INDEXES TO <monitor_user>;
GRANT SELECT ON DBA_OBJECTS TO <monitor_user>;
GRANT SELECT ON DBA_USERS TO <monitor_user>;

-- 以下授权仅在对应功能开关打开时需要。四个开关默认关闭。
-- 单实例未部署 ASM、RAC 或 Data Guard 时，保持对应开关关闭，不要授予这些对象。
-- 单实例若已开启归档日志，可单独打开「采集归档日志」，并授予归档相关视图。
-- 采集 RAC
GRANT SELECT ON GV_$INSTANCE TO <monitor_user>;
-- 采集 ASM
GRANT SELECT ON V_$ASM_DISK_STAT TO <monitor_user>;
GRANT SELECT ON V_$ASM_ALIAS TO <monitor_user>;
GRANT SELECT ON V_$ASM_DISKGROUP TO <monitor_user>;
GRANT SELECT ON V_$ASM_FILE TO <monitor_user>;
-- 采集归档日志：V_$ARCHIVE_DEST，以及用于确认归档模式的 V_$DATABASE。单实例已开启归档时也可单独授予。
-- 本地快速恢复区还需要 V_$RECOVERY_FILE_DEST。ASM 磁盘组还需要 V_$ASM_DISKGROUP。
GRANT SELECT ON V_$RECOVERY_FILE_DEST TO <monitor_user>;
-- 采集 Data Guard：V_$DATAGUARD_STATS。打开 Data Guard 时同样需要 V_$DATABASE。
-- 传输延迟和应用延迟只在物理备库上有数。授权仍在配对主库执行，采集要连到备库。
GRANT SELECT ON V_$DATAGUARD_STATS TO <monitor_user>;
GRANT SELECT ON V_$DATABASE TO <monitor_user>;
GRANT SELECT ON V_$ARCHIVE_DEST TO <monitor_user>;
```

默认指标对应的视图始终需要。ASM、RAC、归档和 Data Guard 的视图只在打开对应开关时需要。开启前先授予权限，未启用的特性保持关闭，避免无效查询和额外开销。单实例未部署 ASM、RAC 或 Data Guard 时保持对应开关关闭；若该单实例已开启归档日志，可单独打开「采集归档日志」。非 CDB 或单个 PDB 使用本地用户；只有从 CDB 根容器监控多个容器时才改用 `C##` 公共用户。各架构在哪里执行上述语句，见「不同架构下的授权位置」。

2. 从实际采集节点验证数据库主机、端口、`service_name` 和监控账号。
3. 填写用户名、密码、服务名称、数据库主机和端口。四个开关默认关闭。单实例未部署 ASM、RAC 或 Data Guard 时，保持对应开关关闭。若该单实例已开启归档日志，可单独打开「采集归档日志」。打开任一开关前，先为监控账号授予对应视图权限。
4. 重启间隔留空则不自动重启。必须带单位，如 `24h`、`12h`、`30m`，单位为 `h`、`m` 或 `s`，不能只填数字。再填写未占用的监听端口和采集间隔（默认 `60` 秒）。
5. 在监控对象表格中选择节点，填写监听端口、主机、端口、实例名称和可选分组。
6. 保存后等待至少一个采集周期。

## 不同架构下的授权位置

上面的 `CREATE USER` / `GRANT` 是权限清单。在哪套库、哪个容器执行，取决于架构。授权打错容器，或打在备库本地，主库上能查到权限，采集器连上的库仍然失败。

| 架构 | 账号 | 在哪里执行 | 采集器连接 |
| --- | --- | --- | --- |
| 非 CDB | 本地用户 | 该数据库 | 该库的 `service_name` |
| 单个 PDB | 该 PDB 的本地用户 | 该 PDB。只在 `CDB$ROOT` 建用户，PDB 会话用不到 | 该 PDB 的 `service_name` |
| 从根容器监控多个容器 | `C##` 公共用户 | 根容器 | 根容器的 `service_name` |
| RAC | 与单实例相同的库级用户 | 任一已打开的实例执行一次。数据字典由各节点共享，不必按节点再建用户 | 实例或 SCAN 的 `service_name`，账号相同 |
| 物理备库 | 备库 Exporter 实际使用的账号 | 与该备库配对的主库、同一个容器 | 备库的主机和 `service_name` |

验收时用采集器相同的用户名、密码和 `service_name` 连接目标库查询。在主库查通，不能代替备库或另一个 PDB 已经授权。

### 物理备库

物理备库平常停在 `MOUNTED`，持续应用主库日志，库不打开。这是正常状态。只读打开时同样不能改数据字典。这两种状态都不能在备库上执行 `CREATE USER` 或 `GRANT`。在配对主库的同一容器授权，等这条重做日志应用到备库后，再在备库上验收。

- 主库和备库使用同名账号：在主库给这个账号授权。物理备库同步的是用户和权限，备库上会出现同名账号。授权语句不写备库地址，也不在备库另建用户。
- 主库采集用 `USER_A`、备库采集用 `USER_B`：在这套主库给 `USER_B` 授权。只给 `USER_A`，备库上的 `USER_B` 仍然没有权限。另一套没有重做关系的主库，即使账号同名也不会同步过来。

传输延迟和应用延迟来自备库上的 `V$DATAGUARD_STATS`。主库打开「采集 Data Guard」也没有这两项。开关打在连接到物理备库的那条采集上，授权仍然在配对主库执行。

备库保持 `MOUNTED` 时，会话、等待、SGA、PGA 和 Data Guard 延迟这些 `V$` 指标可以采集。表空间、不可用索引、无效对象依赖 `DBA_TABLESPACE_USAGE_METRICS`、`DBA_TABLESPACES`、`DBA_INDEXES`、`DBA_OBJECTS` 和 `DBA_USERS`。库未打开时这些查询报 `ORA-01219`，指标缺失不是漏授权。备库以 `READ ONLY` 或 `READ ONLY WITH APPLY` 打开后，这些字典视图才能查。

用下面的语句区分「库没打开」和「还没授权」。在备库上执行：

```sql
SELECT database_role, open_mode FROM v$database;
```

`PHYSICAL STANDBY` 且 `MOUNTED` 时，没有表空间是预期结果。采集日志里 `ORA-01031` 才是权限不足或授权还没应用到备库；`ORA-16000` 或无法在备库执行 `GRANT`，是因为备库不能改数据字典。

### RAC 与 ASM

RAC 的用户和授权属于数据库，不属于某个节点。在任一已打开的实例上授权一次即可。每个要单独展示的实例仍按自己的主机和 `service_name` 建采集，账号用同一个。Oracle 11.2 及以后打开「采集 RAC」即可，授权仍是 `GV_$INSTANCE`。

ASM 指标通过数据库会话查询 `V$ASM_` 视图，不单独登录 `+ASM`。未使用 ASM 时保持「采集 ASM」关闭。归档在 ASM 磁盘组上时授予 `V_$ASM_DISKGROUP`，统计磁盘组容量。归档在本地快速恢复区时授予 `V_$RECOVERY_FILE_DEST`，统计恢复区限额和已用空间。恢复区以外的目录没有归档空间指标。

## 接入前校验

使用 `sqlplus` 连接具体服务；命令会交互式询问密码，不要把密码写入命令行：

```bash
sqlplus monitor@//db.example.com:1521/ORCLPDB1
```

登录后确认账号能够查询所需动态性能视图。也可先验证 TCP 端口：

```bash
nc -vz db.example.com 1521
```

## 页面字段说明

| 页面字段 | 是否必填 | 说明 |
| --- | --- | --- |
| 用户名 | 是 | Oracle 监控账号。 |
| 密码 | 是 | 对应账号密码。 |
| 服务名称 | 是 | Oracle `service_name`，不是 SID。 |
| 监听端口 | 是 | Oracle-Exporter 在采集节点本地暴露 `/metrics` 的端口。 |
| 主机 | 是 | Oracle 数据库主机地址。 |
| 端口 | 是 | Oracle 数据库实际监听端口。 |
| 间隔 | 是 | 采集周期，单位秒，默认 `60`。 |
| 采集 ASM | 否 | 默认关闭。未使用 ASM 时保持关闭。开启前授予对应视图权限，避免无效查询和额外开销。 |
| 采集 RAC | 否 | 默认关闭。单实例未部署 RAC 时保持关闭。开启前授予对应视图权限，避免无效查询和额外开销。 |
| 采集归档日志 | 否 | 默认关闭。未开启归档时保持关闭。单实例若已开启归档日志，可单独打开。ASM 磁盘组授予 `V_$ASM_DISKGROUP`；本地快速恢复区授予 `V_$RECOVERY_FILE_DEST`。 |
| 采集 Data Guard | 否 | 默认关闭。未部署 Data Guard 时保持关闭。传输延迟和应用延迟只在物理备库上采集；授权在配对主库的同一容器执行，等日志应用到备库后再打开。 |
| 查询超时 | 否 | 单次查询最长等待时间，单位秒，默认 `5`。 |
| 最大打开连接 | 否 | 同时打开的数据库连接上限，默认 `10`。 |
| 最大空闲连接 | 否 | 允许保留的空闲连接数。填 0 表示不保留空闲连接；不传时采集程序使用内置默认 10。新建默认 10。 |
| 重启间隔 | 否 | 留空则不自动重启。必须带单位，如 `24h`、`12h`、`30m`，单位为 `h`、`m` 或 `s`，不能只填数字。 |
| 节点 | 是 | 运行 Oracle-Exporter 的采集节点。 |
| 实例名称 | 是 | 平台内展示的实例名称。 |
| 组 | 否 | 实例所属分组。 |

## 接入后验证

保存并等待一个采集周期后，可按实际监听端口检查本地端点，例如：

```bash
curl --fail --silent --show-error "http://127.0.0.1:9161/metrics"
```

随后在平台确认以下指标可查询：

- `oracledb_up_gauge`
- `oracledb_uptime_seconds_gauge`
- `oracledb_sessions_value_gauge`
- `oracledb_tablespace_used_percent_gauge`

## 常见问题

### 登录失败

- 区分 `service_name` 与 SID，并核对主机、数据库端口和账号状态。
- 通过交互式密码提示验证，避免因 shell 转义造成误判。

### exporter 本地端点不可访问

- 不要把数据库端口填入「监听端口」。
- 检查本地端口冲突，并查看 Oracle-Exporter 的进程参数与日志。

### 只有部分指标

- 登录成功不等于具备全部动态性能视图权限；按采集日志中的实际查询错误补齐最小读取权限。
- 磁盘组容量、剩余和使用率随默认采集出现。磁盘读写和按文件类型占用只在「采集 ASM」打开且账号具备视图权限时出现。RAC 和 Data Guard 指标只在对应开关打开且账号具备视图权限时出现。单实例未部署这些组件时保持对应开关关闭。
- 归档空间在「采集归档日志」打开后出现。ASM 磁盘组统计磁盘组容量；本地快速恢复区统计恢复区限额。恢复区以外的目录没有这三项。
- 未启用的特性保持关闭，避免无效查询和额外开销。
- 表空间、会话和资源指标依赖的视图不同，需分别核对权限与目标实例是否提供数据。物理备库保持 `MOUNTED` 时没有表空间、不可用索引和无效对象，见「不同架构下的授权位置」。
