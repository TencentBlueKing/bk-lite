# CMDB 配置采集立即采集

Status: ready

## Problem Statement

配置采集任务保存后，只能等常驻 Telegraf 的下一个周期，或在列表上点「同步」。列表上的「同步」只把 VictoriaMetrics 里已经上报的一轮写入 CMDB，不会叫醒采集。

连通测试走 NATS 直接调用 Stargazer。节点上的 Telegraf 没起来、子配置没推上去、节点到 Stargazer 的 HTTP 不通时，测试仍可能通过，随后正式采集失败。

管理员需要一次可离开的立即采集，看到指令下发、资源采集、数据上报、CMDB 同步做到哪一步，并在失败时看到该步的日志。

## Solution

列表用「立即采集」替换「同步」。「同步」移到任务详情，只把已上报的一轮写入 CMDB，不再叫醒 Telegraf。

立即采集和连通测试都在采集节点上执行 `telegraf --once`。立即采集使用已下发的正式配置。测试使用单独的临时配置，不修改正式配置，也不进入常驻 Telegraf。测试做完后，Stargazer 仍用 NATS 把探测结果送回 CMDB。

去掉保存后自动打出的首次采集。保存并启用后，数据要等下一个周期，或有人点击立即采集。

K8s 采集不进入这套进度，列表上的同步表现保持现状。

## User Stories

1. As a 配置采集管理员, I want to start an immediate collection from the task list, so that I do not wait for the next period to see this task's data.
2. As a 配置采集管理员, I want to leave the progress page and come back to the same run, so that a long collection does not depend on the browser staying open.
3. As a 配置采集管理员, I want a second click by me or another operator to open the run already in progress, so that the same task is not collected twice at once.
4. As a 配置采集管理员, I want each stage to keep a log, and a failure to name the stage and the stable error, so that I can tell a dead Telegraf from a bad credential or a stuck upload.
5. As a 配置采集管理员, I want the connectivity test to enter through the same node Telegraf, so that a broken collector cannot show a green test.
6. As a 配置采集管理员, I want the test to keep per-credential results and not write CMDB instances, so that a test does not become a full collection.
7. As a 配置采集管理员, I want sync status on the list to describe only the latest uploaded round, so that I can see whether CMDB has caught up.
8. As a 配置采集管理员, I want host and network config-file tasks to use the same progress words, with their result path unchanged, so that one page covers both VM reconciliation and direct callback.
9. As a 配置采集管理员, I want to open the latest connectivity test without starting another one, so that I can see whether the channel and credentials already passed.
10. As a 配置采集管理员, I want a failed dispatch, collection, upload, sync, or a stage that never calls back to end that run, so that I can start another immediate collection.

## 链路

### 三条入口

```mermaid
flowchart TD
  save[保存任务]
  period[周期到点]
  clickRun[点击立即采集]
  clickTest[点击测试]
  resident[常驻 Telegraf]
  onceRun["telegraf --once 正式配置"]
  onceTest["telegraf --once 测试配置"]
  collect[Stargazer 正式采集]
  probe[Stargazer 探测]
  vm[指标进入 VictoriaMetrics]
  natsTest[NATS 送回探测结果]
  sync[CMDB 同步]
  testRows[测试结果表]

  save --> resident
  period --> resident
  resident --> collect
  clickRun --> onceRun
  onceRun --> collect
  collect --> vm
  vm --> sync
  clickTest --> onceTest
  onceTest --> probe
  probe --> natsTest
  natsTest --> testRows
```

创建任务时下发的是常驻配置。立即采集这一轮的指令，是点击之后的 `--once`。

### 立即采集

```mermaid
sequenceDiagram
  participant User as 管理员
  participant CMDB as CMDB
  participant Node as 采集节点
  participant SG as Stargazer
  participant VM as VictoriaMetrics

  User->>CMDB: 立即采集
  CMDB->>CMDB: 写下这一轮运行记录
  CMDB->>Node: 执行正式配置的 --once
  Node->>Node: 写入这一次的临时配置
  Node->>SG: HTTP collect_info
  alt 没有接纳
    Node-->>CMDB: 同一条命令回复，标准输出里没有接纳指标
    Note over CMDB: 指令下发失败，本轮结束
  else 202 接纳
    Node-->>CMDB: 同一条命令回复里的接纳结果
    Note over CMDB: 指令下发完成，进入资源采集
    SG->>SG: 资源采集
    alt 采集失败
      SG->>CMDB: NATS 采集进度，完成数和错误码
      Note over CMDB: 停在资源采集，本轮结束
    else 采集成功
      SG->>CMDB: NATS 采集进度，完成数和总数
      Note over CMDB: 阶段进入数据上报
      SG->>VM: 发布指标和完成标记
      SG->>CMDB: NATS 上报进度，同一 round_key
      alt 标记已写入
        Note over CMDB: 立刻排队对账
        CMDB->>VM: 读取这一轮标记和指标
        CMDB->>CMDB: 写入实例
        Note over CMDB: 同步成功则执行完成，失败则停在 CMDB 同步
      else 标记未写入
        Note over CMDB: 停在数据上报，本轮结束
      end
    end
  end
```

这条序列只属于手动执行。周期到点不写运行记录，不发进度回程，数据仍进 VictoriaMetrics，由五分钟守门入库。

### 消息闭环

五段都是成功才进入下一段。失败停在本段，写下 `finished_at`，可以再点立即采集。后面的阶段保持待执行。采集失败停在资源采集，不写成指令下发失败。

| 阶段 | 收口 | 成功 | 失败 |
|---|---|---|---|
| 指令下发 | 这次 `--once` 的命令回复 | 进入资源采集，页面为采集中 | 停在指令下发，本轮结束 |
| 资源采集 | 采集结束时的一条 `receive_collection_progress` | 进入数据上报 | 停在资源采集，本轮结束 |
| 数据上报 | 完成标记结果的一条进度。丢失时，五分钟守门用 VictoriaMetrics 上的同一 `round_key` 补上报成功 | 立刻排队这一轮对账 | 停在数据上报，本轮结束 |
| CMDB 同步 | 对账任务自己的结果。详情里的同步同样写入 | 执行完成 | 停在 CMDB 同步，本轮结束 |
| 回程没到 | 该段预算用完仍没有对应回程 | — | 停在该段，日志为「超过时限，没有收到完成回程」，本轮结束，可以再点 |

2026-12-08 确认：按上表，五个阶段在成功、失败、回程没到三种结局下都会结束本轮，执行进度闭环完整。进行中的阶段只等待到结果或预算用完。下面两种结果按此接受，不再另补通道：

- 进度 NATS 丢失时，页面原因是「超过时限，没有收到完成回程」，不补写「设备没有 SNMP 响应」这类原始错误码。已结束的记录不接收迟到回程。

进度这条消息会到不了 CMDB。采集结束后它用普通 NATS 发到 `bklite.receive_collection_progress`，发出后做 `flush`。`flush` 只表示 NATS 服务器收下了这一条。当时没有 CMDB 订阅者，服务器丢掉这条，不保留，也不补发。2026-12-08 先记下这个传输问题，不改成可重放的通道，页面仍用「超过时限，没有收到完成回程」结束本轮。到不了有三种情况：

- 没发出去。本轮被放弃、这次执行没有带上 `receive_collection_progress`、`round_key` 为空，或发布时连接失败。连接失败只记日志，不重试。
- 发出去时 CMDB 没在订阅。服务重启就属于这种。发布方没有失败日志，CMDB 也没有记到这条已应用。
- CMDB 收到了，但没写入这一轮。任务对不上、没有未结束的运行记录，或 `round_key` 不一致。
- 目标全部不可达时，采集进度按成功进入数据上报，完成标记不写入，本轮停在数据上报并结束。该条已被 `specs/changes/cmdb-collection-test-closed-loop/spec.md` 替代：全部目标失败或不可达时停在资源采集，不上报，不同步。

指令下发不另发进度。节点先把这一次的配置写成临时文件，再启动 `telegraf --once`。Telegraf 按该配置 HTTP 调用 Stargazer。Stargazer 接纳时，响应体带 `collection_request_accepted`，Telegraf 把它打进标准输出，命令回复的状态为已接纳。CMDB 还堵在这次调用上，收到回复后进入资源采集。不为「任务已收到」再发一条 NATS。

配置已经写入、调用 Stargazer 却失败时，也走这条命令回复。连不上、响应不是 202、或响应里没有接纳指标，标准输出里就没有 `collection_request_accepted`。同一条回复的状态为失败，错误是没有接纳指标。CMDB 把指令下发写成失败并结束本轮。Stargazer 没有接住这次调用，发不出进度。命令回复本身没回到 CMDB 时，CMDB 同样把指令下发写成失败，错误是指令没有下发到节点。

采集进度在采集结果出来时发送，上报进度在完成标记结果出来时发送。采集失败不进入数据上报，也不写完成标记。完成标记只表示这一轮数据完整、可以入库，不用来补采集失败的真实错误码。进度 NATS 丢失后，页面原因是超过时限，已结束的记录不再接收迟到的同一 `round_key`。

上报成功后立刻排队对账。五分钟守门继续做周期入库，并只补偿「标记已经在、上报进度没到」的手动轮。它跳过仍标为运行中的任务，不是手动成功后才开始同步的开关。详情同步随时可点，写入 VictoriaMetrics 里最新一轮，不重新执行 `--once`。资源采集还在进行时，这次同步不改变运行记录的阶段。离开资源采集只靠 `receive_collection_progress` 里采集结束的那条消息。

段超时结束本轮之后可以再点。旧的 `--once` 若还在 Stargazer 里跑，新的一枪按 `periodic_in_progress` 终止，不另开一轮产数据。进度页仍没有「放弃本轮并重采」。

同一份正式配置已经有一轮在跑时，Stargazer 的接纳状态是 `duplicate_active`，写在这次 `--once` 的标准输出里，不再发一条 NATS。这次手动执行终止：指令下发记为已完成，不进入资源采集，不发送进度回程，不改 `exec_status`。运行记录以失败结束并写下 `finished_at`，错误码为 `periodic_in_progress`。说明条和执行记录写「周期任务正在采集，本次手动执行已终止。」后面的阶段保持待执行。`--once` 使用的临时文件随进程退出删除，常驻配置不改。结束后可以再点；周期仍在跑时再点，结果相同。

方向反过来时：手动这一轮还没结束，周期刮到同一正式身份，Stargazer 回已在运行，不另开一轮，也不终止这条手动记录。

### 进度回程

Stargazer 在 HTTP 202 之后的过程，只有主动送回，CMDB 才能写进运行记录。回程 subject 是 `receive_collection_progress`。只有这次 `--once` 的接纳状态为 `accepted` 时才发送。`duplicate_active` 不发送。消息包含 `collect_task_id`、`round_key`、阶段（`collect` 或 `upload`）、结果、稳定错误码、完成数、总数、通道。不包含口令、密钥和指标正文。

`round_key` 为空，或对不上未结束的手动运行记录时，不改运行记录。同一轮、同一阶段、同一结果重复到达，只记一次。

| 回程 | 运行记录 |
|---|---|
| 采集成功 | 写下完成数和总数，阶段进入数据上报。本轮尚未结束 |
| 采集失败 | 停在资源采集，执行记录写一句原因，写下 `finished_at` |
| 上报成功 | 阶段停在数据上报，并立刻排队这一轮对账。采集进度还没到也不算失败 |
| 上报失败 | 停在数据上报，错误为采集已结束但标记未到，写下 `finished_at` |

上报进度先到时，阶段进入数据上报。采集进度后到，只补完成数和日志，阶段不退回。详情里的同步随时可点，按现有对账写入 VictoriaMetrics 里最新一轮，不看有没有手动进度。

对账写完且没有实例错误，运行记录进入执行完成。有实例没写上，停在 CMDB 同步，日志分开成功条数和失败条数，并写上实例失败原因。没有实例说明时，按这一轮的决策写一句原因。标记刚发布、VictoriaMetrics 暂时查不到时，对账在现有缓冲内重试。

五分钟守门继续负责周期入库，并作为手动运行丢失上报进度时的补偿。标记上的 `round_key` 对上未结束的手动记录、且上报进度还没到时，按上报成功收口这一条。没有未结束记录时，不新建运行记录。

配置文件的手动执行使用同一条采集进度。数据仍走 `receive_config_file_result`，落库结果直接是成功或失败。周期的配置文件只保留原来的结果回程，不登记这条进度。

连通测试不使用这条进度。探测行仍走 `receive_access_check_result`。

### 连通测试

```mermaid
sequenceDiagram
  participant User as 管理员
  participant CMDB as CMDB
  participant Node as 采集节点
  participant SG as Stargazer

  User->>CMDB: 测试
  CMDB->>CMDB: 先写下测试记录
  CMDB->>Node: 执行测试配置的 --once
  Node->>SG: 探测入口
  SG-->>Node: 202 接纳
  Node-->>CMDB: 通道已接通
  Note over CMDB: 指令下发完成
  SG->>SG: 对每个目标、每条凭据做探测
  SG->>CMDB: NATS 送回探测行
  Note over CMDB: 凭据和网络结论以回程为准
```

`--once` 没有打出去、节点正忙、没有接纳指标时，CMDB 在指令下发记失败，不等 NATS。回程没到则记探测超时。

周期采集或立即采集进行中不能发起测试，仍可查看上一次。本地已经知道时，不发 `--once`，不替换测试记录，错误码 `collect_running`。本地看不出来时，测试 `--once` 打到探测入口；Stargazer 发现该任务正式采集身份已有一轮，接纳结果带回 `periodic_in_progress`。CMDB 同样拒绝，不写探测行，不替换已有测试记录。

测试情况可以单独查询。查询只读该任务当前这一条测试记录，不执行 `--once`，不新建记录。一个任务仍只有一条测试记录，不做历史列表。从未测试时返回尚未测试。进行中返回状态和完成数。结束后返回通道结论；通道成功才带凭据行。通道失败时记录里有状态和错误码，页面只显示失败原因，不把未探测的行显示成凭据结论。

### 配置文件

主机配置文件和网络配置文件仍由 Telegraf 叫醒 Stargazer。结果不进 VictoriaMetrics，由 NATS 直接回 CMDB 并落库。下面这张图是手动执行。周期只保留结果回程和落库，不写五段运行记录。

```mermaid
sequenceDiagram
  participant Node as 采集节点
  participant SG as Stargazer
  participant CMDB as CMDB

  Node->>SG: 叫醒这一轮
  SG->>SG: 采集配置文件
  SG->>CMDB: NATS 送回采集结果
  Note over CMDB: 数据上报完成
  CMDB->>CMDB: 落库
  Note over CMDB: 落库成功即同步成功，失败即同步失败
```

## 进度和同步状态

服务端按运行记录推进阶段。页面可以离开，回来仍读同一条记录。每一段完成或失败追加一条日志：时间、阶段、结果、稳定错误码、目标。不记录口令、密钥和采集正文。失败后，后面的阶段保持待执行。

| 阶段 | 完成 | 失败日志 |
|---|---|---|
| 指令下发 | 这一轮 `--once` 被 Stargazer 接纳 | 节点正忙、Telegraf 未执行、没有接纳指标。本轮结束 |
| 资源采集 | 这一轮的采集进度回程到达且结果为成功 | 凭据失败、网络失败、目标超时，带完成数和总数。本轮结束 |
| 数据上报 | 这一轮的上报进度回程到达。走 VictoriaMetrics 的任务，指标和完成标记仍要进 VictoriaMetrics | 采集已结束但标记未到。本轮结束 |
| CMDB 同步 | 这次对账或详情同步写完这一轮且没有实例错误 | 入库异常，写明失败对象。本轮结束 |
| 执行完成 | 同步成功 | 运行记录已结束 |

接纳状态为 `duplicate_active` 时不进入上表的后续阶段。指令下发记完成，运行记录失败结束，错误码 `periodic_in_progress`。

采集任务上不再保存同步状态。周期采集和手动采集的成败都看现有 `exec_status` 和运行记录。详情里的同步不看状态，随时写入 VictoriaMetrics 里最新一轮，不重新叫醒 Telegraf。

有的实例写上、有的没写上时，这次手动运行记失败，日志分开成功条数和失败条数。

配置文件没有单独的待同步窗口：NATS 回程视为数据上报完成，同一次落库的结果直接写进运行记录，成功或失败。

网络设备同时有拓扑通道时，两个通道属于同一轮。一个通道上报失败，数据上报记失败并写明通道。残缺一轮不参与删除。设备和拓扑分两次 `--once`。同一节点同时只有一个 `--once`，后到的一枪在指令下发结束，原因是节点正忙，不进入采集。先到的一枪若该任务已有通道在采集，整次手动执行按 `periodic_in_progress` 终止，不再打后一枪。

## Implementation Decisions

- 去掉保存后的自动首次采集。已排队、尚未执行的首次采集不再打出。
- 正式一次性配置身份保持 `cmdb_<任务 id>`，拓扑通道保持 `cmdb_<任务 id>_topology`。
- 测试一次性配置身份为 `cmdb_<任务 id>_test`，拓扑测试为 `cmdb_<任务 id>_topology_test`。它只存在于这一次执行的临时文件中，不写入常驻 Telegraf。
- 测试配置以节点上当前正式配置为底，只改成探测入口。不按数据库另算一套可能和节点不一致的参数。
- 测试请求进入 Stargazer 的探测，不进入正式采集，不发布指标，不写实例，不改凭据冷冻和亲和。
- 立即采集和周期采集使用同一份正式请求身份。手动点击时若该身份已有一轮在跑，本次手动执行按 `periodic_in_progress` 终止，不跟随那一轮，不另开指纹，不中途取消正在跑的周期。手动轮进行中，周期刮到同一身份则不再开新轮，手动记录继续。
- 一个采集任务同时只有一轮正在产生数据的采集。第二个人打开同一条运行记录。
- 测试进行中不能开始该任务的立即采集。立即采集或周期这一轮进行中，不能开始该任务的测试，已有测试记录保持不变。本地能判断时直接拒绝。正式采集租约只在 Stargazer 时，由测试 `--once` 的接纳结果 `periodic_in_progress` 拒绝，不写探测行。
- 同一采集节点同时只有一个 CMDB `--once`。后到的一枪停在指令下发，原因是节点正忙，不进入采集。网络设备不靠重叠的两枪去采另一个通道。
- 运行记录在下发之前就创建，使测试回程和采集阶段都能对上这一次。
- 接纳结果和完成标记携带同一次运行身份，进度不靠「这个任务的下一枚标记」猜测轮次。
- 资源采集的完成数、总数和稳定错误码可查询，不从日志尾部解析。
- 阶段由服务端推进。页面只读取运行记录。
- 某一段在预算内仍没有对应回程时，运行停在该段，错误码为 `stage_timeout`，日志为「超过时限，没有收到完成回程」，并写下 `finished_at`。可以再点。已结束的记录不接收迟到的同一 `round_key`。旧轮若仍在 Stargazer 中，新的一枪按 `periodic_in_progress` 终止。进度页没有「放弃本轮并重采」。`periodic_in_progress` 同样写下 `finished_at`。
- 采集开关只停周期下发。开关关闭时立即采集仍可点，这一轮临时下发配置，执行后撤回，不恢复周期采集。权限与现在的执行权限相同。记录操作者。
- 连通测试的对象范围保持现有范围。SNMP、IPMI 的采集工具不改。
- 测试情况查询沿用现有读取接口。它只返回该任务当前这一条测试记录，不发起测试。
- `--once` 仍只支持 Linux 节点。其他系统在指令下发失败，并写明原因。
- K8s 不使用这套进度。
- 五段进度和 `receive_collection_progress` 只属于手动执行的那一轮。周期采集不写运行记录，不发这条进度。
- 允许立即采集的非 K8s 插件都走这套手动进度，包括 IP 和其他。K8s 不进入。
- 走 VictoriaMetrics 对账的任务，手动执行的指标和完成标记仍进 VictoriaMetrics。进度回程不携带指标正文。
- 主机配置文件、网络配置文件的手动执行使用同一套阶段名称。采集进度走 `receive_collection_progress`，数据上报走原有结果回程，落库结果直接是成功或失败。
- 采集任务不保存同步状态。`sync_status` 和 `sync_round` 已从任务表删除。详情同步随时可点，走现有对账，写入 VictoriaMetrics 里最新一轮。
- 列表上的「采集状态」不新增列。进行中的立即采集看运行记录的阶段；周期采集的成败仍看现有 `exec_status`。
- 接纳结果没有 `round_key` 时，手动执行停在指令下发并结束。这种记录无法再配对。
- 已有 `round_key` 为空且未结束的手动记录，上线前按缺少轮次身份收口并写上结束时间。否则该任务不能再次立即采集，也不能开始测试。

## 表结构

任务表不再增加同步列。`sync_status` 和 `sync_round` 已删除。`exec_status` 继续表示采集执行结果。

「数据上报时间」继续用现有 `collect_digest.last_time`。「同步时间」继续用现有 `exec_time`。不为这两个时间加列。

### 新增运行记录

一次立即采集一行。页面离开后仍读这一行。

| 列 | 含义 |
|---|---|
| `collect_task` | 属于哪条采集任务 |
| `stage` | `dispatch` 指令下发、`collect` 资源采集、`upload` 数据上报、`sync` CMDB 同步、`finished` 执行完成、`failed` 停在当前段 |
| `round_key` | 与 Stargazer 接纳和完成标记相同的那一次身份；还没接纳时为空 |
| `operator` | 谁点击的 |
| `started_at` / `finished_at` | 开始、结束 |
| `error_stage` / `error_code` | 失败停在哪一段、稳定错误码 |
| `logs` | 有界日志。每条包含时间、阶段、结果、错误码、目标、通道、完成数、总数。完成数和总数是字段，不从结果句子里解析。不放口令、密钥和采集正文 |

同一个采集任务同时只能有一行 `finished_at` 为空。结束后保留；下次再点立即采集才新建。周期采集不写这张表。

### 不改的表

| 表 | 原因 |
|---|---|
| 连通测试表和测试行 | 通道失败用现有状态和错误码；凭据结论仍写行 |
| 首次采集运行表 | 不再写入，结构不动 |
| 节点子配置 | 测试配置只在一次 `--once` 的临时文件里，不落库 |
| `exec_status`、`exec_time`、`collect_digest` | 不改列 |

## 前端设计

原型可在 `specs/changes/cmdb-immediate-collection/prototype.html` 里点击。原型数据只在浏览器本地，用来确认页面和状态，不是正式实现。

页面变化在列表、立即采集进度页、任务详情里的同步、测试情况查询和连通测试抽屉。进度页是任务下的独立页面，带任务编号，可以返回列表；运行记录仍在服务端，回来看到的是同一轮。列表、进度页和详情同步已按原型确认。测试情况查询是确认后补上的：保留现有「测试情况」列，查看不重新测试。返回原列表和筛选以 `specs/changes/cmdb-collection-test-closed-loop/spec.md` 为准：列表把关键字、采集状态和页码写进地址，进度页按 `from` 返回。

```mermaid
flowchart LR
  list[任务列表]
  progress[立即采集进度页]
  detail[任务详情]
  test[测试结果抽屉]
  list -->|立即采集| progress
  list -->|详情| detail
  list -->|测试情况 · 查看| test
  list -->|测试| test
  detail -->|同步最新一轮| progress
```

### 列表

现有「状态」列改名为「采集状态」，仍读 `exec_status`。不再新增「同步状态」列。数据上报时间、同步时间沿用现有列。

操作列改为：详情、立即采集、测试、更多。列表上不再放「同步」。详情里的同步按钮不按状态禁用。

保留现有「测试情况」列，放在操作列之前。范围内的任务显示「查看」，范围外显示 —。查看打开同一抽屉，只读最近一次测试。

- 采集开关关闭：立即采集仍可点。立即同步仍不可点。
- 这一轮还没结束：再点立即采集，打开同一进度页，不新开一轮。
- 测试进行中：立即采集不可点。立即采集或周期这一轮进行中：测试不可点。
- K8s 行没有立即采集。
- 没有测试按钮的对象保持今天的范围。SNMP、IPMI 仍走采集工具，不在这列加测试。

### 进度页

标题为「立即采集 · 任务名」。右侧是当前阶段。下面四项：采集目标、采集插件、采集节点、执行方式。执行方式固定为手动采集。

五步从左到右：指令下发、资源采集、数据上报、CMDB 同步、执行完成。完成的步骤打勾，当前步骤转动，失败停在该步并标红，后面的步骤保持待执行。

说明条只写当前阶段在等什么。例如资源采集中写「正在采集目标资源」；上报完成后、同步还没开始写「数据已上报，等待同步」。

执行记录按时间倒序可看，实际展示按发生顺序排列。每一行是阶段、一句结果、时间。失败行写一句原因：稳定错误码对应的说明，或实例上的失败说明。不写异常堆栈、异常类名和代码路径，也不出现口令、密钥和采集正文。

配置文件的第三步名称仍是数据上报，说明写成「结果已送达 CMDB」，不写 VictoriaMetrics。送达后直接进入同步结果。

非 Linux 节点、节点正忙、没有接纳指标，都停在指令下发。周期已在采集时，指令下发打勾，说明条为「周期任务正在采集，本次手动执行已终止。」运行状态为失败，资源采集及之后保持待执行，采集状态不变。

进度页不提供「放弃本轮并重采」，也不提供「重新采集」。

### 详情里的同步

详情保留现有任务信息。同步按钮一直可点，不按采集结果或有没有手动进度禁用。

点击之后把 VictoriaMetrics 里最新一轮写入 CMDB，不执行 `--once`。运行记录还停在资源采集时，进度页保持资源采集，不因这次同步进入 CMDB 同步。阶段离开资源采集，只在收到采集结束的 `receive_collection_progress` 之后。那时成功进入数据上报，失败则停在资源采集并结束。已经进入数据上报之后，这次对账写完才把进度页带进 CMDB 同步，成功再到执行完成。

### 连通测试

测试仍从列表的「测试」进入，结果仍用现在的抽屉，不打开五步进度页。「测试」会发起一次。进行中再点「测试」不开第二枪。

「测试情况」里的「查看」不发起测试。它读取该任务当前这一条记录：

| 记录 | 抽屉 |
|---|---|
| 没有记录 | 尚未测试 |
| 进行中 | 测试中，以及已完成数和总数。关掉再打开仍是这一条 |
| 通道已接通且探测结束 | 通道结论，下面是目标、凭据、结论、说明 |
| 通道失败 | 只有失败原因，不出现凭据可用 |

抽屉先给出通道结论：这一枪是否被 Stargazer 接纳。通道失败时只显示失败原因，不出现「凭据可用」。通道成功后，下面仍是目标、凭据、结论、说明。查看和测试都不改列表上的采集状态。立即采集进行中仍可查看，但不能发起新的测试。

## 实施过程

前一步验收通过，再做下一步。每一步按「TDD 方案」里对应切片先写一条失败测试，再写刚好让它通过的实现。完整性方案在这些切片都通过之后收口，不在开工时把全部场景一次写成测试。

1. 表结构。加上运行记录表。确认其他表没有迁移。任务上的 `sync_status`、`sync_round` 已删除。
2. 轮次身份。接纳结果和完成标记携带同一次身份。这一步完成前，不把进度挂到「下一枚标记」上。
3. 立即采集后端。点击后先写运行记录，再执行正式配置的 `--once`。服务端推进五个阶段。覆盖单飞、周期已在采集时终止本次手动执行、节点正忙、没有接纳指标和段超时。段超时写下 `finished_at`。此步只要求接口能读到记录、阶段和日志。
4. 停掉自动首次采集。保存任务不再创建首次采集运行。已经排队、尚未打出的不再执行。
5. 连通测试改前门。测试记录先于 `--once`。临时配置不进入常驻 Telegraf，也不改正式配置。探测结果仍走现有 NATS 回程。与立即采集互斥。读取接口仍返回这一条记录；通道失败在 `--once` 返回后即可查到，不必等 NATS。
6. 配置文件。主机配置文件和网络配置文件使用同一套阶段名。NATS 回程完成数据上报，落库结果直接写进运行记录。残缺的网络双通道不参与删除。
7. 页面。按「前端设计」实现列表、进度页、详情同步、测试情况查询和测试抽屉。K8s 不出现立即采集。K8s 和配置文件的测试情况列为 —。详情同步不按状态禁用。

## Testing Decisions

测外部可观察的行为：点一次只产生一轮，第二个人看到同一轮，周期不把同一任务再采一遍，测试不写实例。行为清单见下面两节；本节只锁断言口径。

- 期望值使用独立字面量，例如配置身份 `cmdb_15`、错误码 `node_busy`。
- 立即采集、进度、详情同步、测试发起和测试情况查询都从 HTTP 响应断言。节点、Stargazer、完成标记和配置文件回程在进程边界用替身注入。
- 日志断言稳定错误码，并断言口令和采集正文不出现。
- 改动代码覆盖率不低于 75%。切片循环跑对应文件；收口时跑「完整性测试方案」里的命令。

## 完整性测试方案

本节约定收口时必须同时为绿的场景。它证明整条需求闭合，包含组合路径和既有行为。开发过程中不把这些场景提前全部写成测试。

不启动真实 Telegraf、VictoriaMetrics 或 NATS broker。完成标记、探测回程和配置文件回程由测试替身按既有协议注入。

收口文件：

| 层 | 文件 |
|---|---|
| 接口旅程 | `server/apps/cmdb/tests/bdd/immediate_collection.feature` 与同目录 `test_immediate_collection_bdd.py` |
| 页面规则 | `web/src/app/cmdb/(pages)/assetManage/autoDiscovery/collection/profess/__tests__/immediateCollectionActions.test.ts` |

中文 Gherkin，`# language: zh-CN`。一个 feature 覆盖下面全部场景。

正常路径：

1. MySQL 任务立即采集被接纳，进度进入资源采集。注入同一 `round_key` 的上报进度后，采集状态为成功，并排队对账。详情同步不看同步状态，节点没有被再调一次。没有上报进度、但注入了同一 `round_key` 的完成标记时，守门补偿同样收口这一条运行记录。
2. 另一人再次立即采集，读到的运行记录编号与第一次相同。
3. 测试情况：从未测试为尚未测试；发起后查看为进行中；通道接通且回程到达后能看到凭据行；通道失败只有失败原因。查看不改变采集状态。
4. 配置文件任务在结果回程并落库成功后，运行记录进入执行完成。
5. 保存并启用任务后，没有新的首次采集运行。

边界：

1. 任务关闭时立即采集被拒绝，节点没有收到执行。
2. 非 Linux、节点正忙、没有接纳指标，都停在指令下发，同步状态保持上一轮。
3. 周期一轮尚未结束时立即采集被终止。正式请求身份仍是 `cmdb_<任务 id>`。运行记录已结束，错误码为 `periodic_in_progress`，同步状态和采集状态保持点击前的值。再点一次，在周期仍未结束时得到另一条同样终止的记录。
4. 测试进行中不能立即采集。立即采集或周期一轮进行中不能发起测试，已有测试记录不变，仍可查看上一次测试。
5. 网络双通道有一个通道上报失败时，数据上报为失败，不产生删除。
6. 有实例没写上时同步状态为失败，日志中的成功条数和失败条数与替身给出的字面量一致。
7. 某一段超时后，运行记录已结束，错误停在该段，日志为超过时限。再次点击可以新开一轮。旧轮若仍在 Stargazer 中，新一轮以 `periodic_in_progress` 结束，不产生第二轮数据。
8. 无执行权限得到 403。
9. 存量任务的同步状态为空，不从旧的 `exec_status` 回填。
10. K8s 任务没有立即采集进度，同步状态保持空。配置文件和 K8s 的测试情况为不可查。

既有用例保持通过：`test_collect_access_check.py`、`test_telegraf_oneshot_service.py`、`test_round_complete.py`。首次采集相关用例改为断言保存后不打出。

收口命令：

```bash
cd server && uv run pytest apps/cmdb/tests/test_immediate_collection_views.py apps/cmdb/tests/test_immediate_collection_round_pure.py apps/cmdb/tests/bdd/test_immediate_collection_bdd.py apps/cmdb/tests/test_collect_access_check.py apps/cmdb/tests/test_first_collection_task.py apps/node_mgmt/tests/test_telegraf_oneshot_service.py --no-cov
cd agents/stargazer && uv run pytest tests/test_round_complete.py --no-cov
cd web && pnpm exec vitest run "src/app/cmdb/(pages)/assetManage/autoDiscovery/collection/profess/__tests__/immediateCollectionActions.test.ts"
```

合并前再跑 `cd server && make test`。数据库用例沿用现有 PostgreSQL 测试库。

## TDD 方案

一次只红一条。该条变绿后才写下一条。重构留到该切片的行为稳定之后。下面的顺序就是实施顺序。

### 接缝

| 接缝 | 观察方式 |
|---|---|
| 立即采集 | `POST /api/collect/{id}/collect_now/` |
| 进度 | `GET /api/collect/{id}/collect_run/`，进行中返回这一轮，结束后返回最近一轮 |
| 详情同步 | 现有 `POST /api/collect/{id}/exec_task/`，随时写入最新一轮 |
| 发起测试 | 现有 `POST /api/collect/{id}/access_check/` |
| 测试情况查询 | 现有 `GET /api/collect/{id}/access_check/` |
| 轮次配对 | 纯函数：接纳与完成标记的 `round_key` 相同才算同一轮 |
| 节点一次执行 | 现有节点入口的返回：已接纳、已在运行、节点正忙、非 Linux。测试配置只出现在这一次调用的临时内容里，进程退出后删除 |
| 完成标记 | Stargazer 完成标记带上与接纳相同的 `round_key` |
| 探测回程 | 现有 `receive_access_check_result` |
| 配置文件回程 | 现有 `receive_config_file_result` |
| 页面可点规则 | 纯函数：给定任务行，返回立即采集、测试、查看是否可点 |

页面组件、Redis 租约字段、日志拼接函数和原型 HTML 不是接缝。

### 切片

1. 表结构。红：新任务的进度接口没有运行记录。绿：迁移。文件 `test_immediate_collection_views.py`。`sync_status`、`sync_round` 不再作为验收项。
2. 轮次身份。红：`round_key` 同为 `round-15` 时配成一对；任务相同但 `round_key` 一个是 `round-15`、一个是 `round-16` 时不配对。绿：配对函数，以及 Stargazer 完成标记写出 `round_key`。文件 `test_immediate_collection_round_pure.py`、`agents/stargazer/tests/test_round_complete.py`。
3. 立即采集，仍在 `test_immediate_collection_views.py`，每条单独变绿：
   - 点击后进度为指令下发，节点收到正式配置 `cmdb_15`。
   - 注入接纳后进度为资源采集。
   - 注入 `duplicate_active` 后运行记录已结束，错误码为 `periodic_in_progress`，不改 `exec_status`，节点临时配置不落库。
   - 注入同一 `round_key` 的上报进度后，阶段为数据上报并排队对账。没有上报进度时，注入同一 `round_key` 的完成标记，同样收口这一条。
   - 详情同步不另打 `--once`，节点调用次数仍是 1。
   - 替身给出成功 2 条、失败 1 条时，运行记录失败，日志含这两个数。
   - 未结束时再次点击，两次进度的运行编号都是 `run-15`。
   - 任务关闭被拒绝，节点调用次数为 0。
   - 非 Linux 与节点正忙都停在指令下发。
   - 无执行权限为 403。
   - 节点回复没有接纳指标时，指令下发失败并结束，不依赖进度回程。
   - 段超时后运行记录已结束。再次点击得到新的运行编号。注入迟到的同一 `round_key` 进度不改变已结束记录。旧轮仍在跑时，新一轮以 `periodic_in_progress` 结束。
4. 停首次采集。先把现有首次采集测试改成期望「保存后没有新运行」，看到失败，再去掉自动打出。已排队、尚未执行的运行被跳过。
5. 连通测试，补在 `test_collect_access_check.py`：
   - 发起后立刻查看为进行中，节点收到临时配置 `cmdb_15_test`，正式配置原文不变，没有新增常驻子配置。
   - 节点正忙时查看为通道失败，响应里没有凭据可用。
   - 探测回程写入凭据行，实例数不变。
   - 从未测试的查看为尚未测试，节点调用次数为 0。
   - 立即采集进行中不能发起测试；测试进行中不能立即采集。两种情况下查看仍返回已有记录。
6. 配置文件，仍走进度接口：
   - 回程且落库成功后，进度为执行完成。
   - 落库失败时进度已过数据上报，错误停在同步。
   - 两个通道里一个失败时，不产生删除。
7. 页面。红：K8s 行没有立即采集；采集开关关闭时立即采集仍可点；测试进行中立即采集不可点；采集进行中测试不可点、查看可点。绿：页面规则纯函数，再接到列表和详情。文件为上面的 `immediateCollectionActions.test.ts`。详情同步按钮不按状态禁用。

切片 7 开始前，切片 1 到 6 的接口已经可单独读到记录、阶段和日志。

## Out of Scope

- 修改 K8s 采集的触发、进度和同步状态。
- 修改常驻 Telegraf 的正式采集配置形态。
- 修改 SNMP、IPMI 采集工具。
- 中途取消正在采集的一轮，或自动抢占周期轮次。
- 为指令下发或「任务已收到」另发一条进度 NATS。
- 把采集失败写进完成标记，让五分钟守门补上真实错误码。进度丢失时，页面原因是超过时限。
- 在执行记录中展示采集正文。
- 把连通测试扩展到当前范围以外的对象。该条已被 `specs/changes/cmdb-collection-test-closed-loop/spec.md` 替代。
- 保存任务时自动打出一轮采集。

## Further Notes

产品行为、完整性测试方案和 TDD 方案已于 2026-12-02 确认。2026-12-04 补充：手动执行的资源采集和数据上报由 Stargazer 用 `receive_collection_progress` 送回，该回程不用于周期采集；周期已在采集时，本次手动执行终止，不跟随那一轮。同日补上三条：周期进行中不能测试，且不替换已有测试记录；同一节点后到的 `--once` 结束并不采集；上报进度可以先到，数据未写入时详情里可以手动同步。2026-12-07：任务表的 `sync_status`、`sync_round` 删除。同步不看这两个值，详情按钮随时可点。切片 1 到 6 的接口和切片 7 的列表规则已落地。进度页、详情里的五步展示和收口 Gherkin 还没做。单飞范围是一个采集任务一轮；若要改成全系统同时只许一个立即采集，先改本文。2026-12-08 确认消息闭环完整：成功进入下一段或执行完成，失败停在本段并结束，回程没到则段超时结束。进度丢失只显示超过时限。目标全部不可达原先停在数据上报，现已被 `specs/changes/cmdb-collection-test-closed-loop/spec.md` 改为停在资源采集。同日记录进度 NATS 会丢的三种情况，传输不改。段超时写下 `finished_at`；完成标记补上上报时同样排队对账。`test_immediate_collection_views.py` 30 项通过，覆盖指令下发失败、采集失败、上报失败、同步成功和失败、段超时、迟到回程不改已结束记录，以及没有上报进度时由完成标记排队同步并在对账后结束。2026-12-09：资源采集进行中，详情同步只写入 VictoriaMetrics 里已有的一轮，不扭转阶段。离开资源采集只靠采集结束的进度消息。
