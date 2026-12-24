# 配置采集测试覆盖与立即采集失败闭环

Status: done

术语沿用 `CONTEXT.md`。一行测试结果是一次凭据尝试或一次无登录探测的结论，不是新的采集任务，也不是一次采集运行。端口、协议和区域属于目标，不属于凭据。

本变更扩大已实施的连通性测试范围，并补上立即采集的失败上浮、共用原因码，以及进度页返回原列表。`specs/changes/cmdb-collection-access-check/spec.md` 第 1.3 节的 13 个对象锁定，在本规格确认并实施后由本文替代。测试与立即采集仍是两条动作。

## Problem Statement

配置采集管理员需要在正式采集前判断任务能不能连上目标。现在只有 13 个模型能点「测试」。主机、中间件、脚本库、SSL、Dell Unity、IPMI、网络设备配置文件、SNMP、Redfish、自定义插件和企业版对象都没有这条测试。范围判断只看 `model_id`，自定义插件如果落到 MySQL 这类已开放模型上，会走错探测。

SSL 测试现在只要域名非空就记通过，没有真正握手。立即采集里，域名错误的行失败会被目标成功盖掉，失败实例的颁发者和时间可能被空值写回。全部目标不可达时，进度停在数据上报，页面写「采集已结束，但完成标记没有写入」。

测试抽屉和立即采集进度各用一套原因文案。缺翻译时说明列是空白。从立即采集进度返回时，页面落到插件总览，关键字、采集状态和页码都丢了。

## Solution

除 K8s 和 IP 发现外，每个已保存的配置采集任务和自定义插件都提供测试。测试只做该通道的最小探测，不拉完整清单，不写 CMDB。范围内对象都补真实探测。「不能测」只留给插件尚未交付探测时的临时结果。

立即采集仍做完整采集和写入。行失败保留到目标和同步。全部目标失败或不可达时停在资源采集。部分失败时，成功目标继续写入，失败目标保持原值，本轮记失败。

测试和立即采集共用同一套目标结论、说明码和中文。运行阶段码只出现在立即采集进度里。

进度页按进入时的列表地址返回。列表把插件、全部任务、关键字、采集状态、页码和每页条数写进地址。

## User Stories

1. As a 配置采集管理员, I want 除 K8s 和 IP 发现外的已保存任务都能测试, so that 我能在正式采集前看到网络、凭据或握手是否可用。
2. As a 配置采集管理员, I want SSL 每个域名都真正握手, so that 域名正确和域名错误能分开，过期或自签证书仍算通过。
3. As a 配置采集管理员, I want 脚本任务用平台通用测试脚本证明通道和凭据, so that 测试不会执行用户自己的采集脚本，也不会把配置文件内容采回来。
4. As a 配置采集管理员, I want Redis、MongoDB 这类带服务凭据的对象在主机通道之后再测服务凭据, so that 主机通了但服务密码错时能看出来。
5. As a 配置采集管理员, I want 立即采集失败时看到稳定原因，并且失败实例保持原值, so that 错误域名不会把证书时效清空，全部失败也不会显示成完成标记没写上。
6. As a 配置采集管理员, I want 测试抽屉和立即采集进度用同一句中文说明同一原因, so that 我不用对照两套码表。
7. As a 配置采集管理员, I want 从立即采集进度回到进入时的列表和筛选, so that 我不用重新选插件、关键字和页码。

## 链路

测试和立即采集从列表分开进入。浏览器只访问 CMDB。测试走临时 `--once` 和探测，结果进测试抽屉，不写 CMDB。立即采集走正式配置的 `--once` 和完整采集，再上报、同步。两类动作共用原因码，不共用结果表。

```mermaid
flowchart TD
  list[任务列表]
  testClick[点击测试]
  runClick[点击立即采集]
  onceTest["临时 telegraf --once"]
  onceRun["正式配置 telegraf --once"]
  probe[Stargazer 最小探测]
  collect[Stargazer 完整采集]
  testRows[测试结果抽屉]
  progress[立即采集进度页]
  cmdb[(CMDB 实例)]

  list --> testClick
  list --> runClick
  testClick --> onceTest
  onceTest --> probe
  probe --> testRows
  runClick --> onceRun
  onceRun --> collect
  collect --> progress
  collect --> cmdb
  progress -->|返回 from| list
```

K8s 和 IP 发现不进入测试。K8s 也不进入立即采集进度。

### 测试共用前门

范围内每一种类型都走这一段。类型差别从「按通道探测」开始。

```mermaid
sequenceDiagram
  participant User as 管理员
  participant CMDB as CMDB
  participant Node as 采集节点
  participant SG as Stargazer

  User->>CMDB: 点击测试
  CMDB->>CMDB: 校验权限、范围、互斥
  alt 范围外或正在采集
    CMDB-->>User: 拒绝，不连接
  else 可以开始
    CMDB->>CMDB: 写下测试头和待测行
    CMDB->>Node: 执行测试配置的 --once
    Node->>SG: 探测入口
    SG-->>Node: 接纳
    Node-->>CMDB: 通道已接通
    SG->>SG: 按通道做最小探测
    SG->>CMDB: NATS 送回探测行
    CMDB-->>User: 抽屉显示目标、凭据、结论、说明
  end
```

`--once` 没有打出去、节点正忙、没有接纳时，抽屉只显示通道失败，不出现凭据结论。测试不调用完整采集，不写实例，不改启用和采集状态。

### 测试按通道分流

```mermaid
flowchart TD
  admit[探测已接纳]
  scope{范围判断}
  admit --> scope
  scope -->|K8s 或 IP 发现| reject[拒绝]
  scope -->|自定义插件| custom[通用测试脚本]
  scope -->|物理服务器| proto{采集协议}
  proto -->|SSH| linux[Linux 通用测试脚本]
  proto -->|IPMI| ipmi[会话后读取电源状态]
  proto -->|Redfish| redfish[读取 Redfish 根路径]
  scope -->|其他对象| channel{通道}

  channel -->|协议库| db[登录并做一次最小读取]
  channel -->|云、虚拟化、存储 API| api[登录或读一次身份、系统信息]
  channel -->|REST 中间件| rest[健康检查或登录]
  channel -->|SNMP| snmp[最小 SNMP GET]
  channel -->|Redfish| redfish
  channel -->|IPMI| ipmi
  channel -->|SSL| ssl[每个域名真实握手]
  channel -->|网络设备配置文件| cli[SSH 或 Telnet 登录，必要时 Enable]
  channel -->|Linux 或 Unix 脚本| linux
  channel -->|Windows 脚本| win{正式采集通道}
  win -->|社区 SSH 对象| linux
  win -->|WinRM 对象| winrm[WinRM 通用测试脚本]
  channel -->|带服务凭据| svc[先测主机通道，再测服务凭据]

  custom --> rows[写回测试行]
  db --> rows
  api --> rows
  rest --> rows
  snmp --> rows
  redfish --> rows
  ipmi --> rows
  ssl --> rows
  cli --> rows
  linux --> rows
  winrm --> rows
  svc --> rows
```

自定义插件即使目标模型是 MySQL，也走通用测试脚本。物理服务器先看采集协议，再进入对应探测。

### 协议库、API、SNMP、Redfish

这几类都是：连上目标，用任务凭据做一次最小读取，然后结束。不拉完整清单。

```mermaid
flowchart TD
  start[一个目标的一条凭据]
  cred{有生效凭据?}
  start --> cred
  cred -->|否| none[凭据未配置]
  cred -->|是| pre{共享端口预检}
  pre -->|失败| net[网络不通，其余凭据未测]
  pre -->|通过或不做共享预检| probe[最小探测]
  probe --> ok{结果}
  ok -->|登录或最小读取成功| pass[凭据可用]
  ok -->|身份被拒绝| auth[凭据不正确]
  ok -->|权限不够| deny[权限不足]
  ok -->|超时或无回包| wait[无响应]
  ok -->|协议或证书不符| tls[协议或证书不符]
  ok -->|连不上| net2[网络不通]
  ok -->|服务不可用| svc[服务不可用]
```

协议库的最小读取是登录后读版本。云和虚拟化读地域、账号或集群身份。存储 API 读一次系统信息。SNMP 做最小 GET。Redfish 读根路径。Dell Unity 与 NetApp 同类，读一次系统信息，401 为凭据不正确，403 为权限不足。

### SSL

SSL 没有登录凭据。每个域名一行，并且真正握手。

```mermaid
flowchart TD
  domain[一个证书域名]
  empty{域名是否为空?}
  domain --> empty
  empty -->|是| miss[探测异常，域名缺失]
  empty -->|否| dns{能否解析?}
  dns -->|否| dnsFail[网络不通，解析失败]
  dns -->|是| tcp{443 能否连上?}
  tcp -->|拒绝| refuse[网络不通，连接被拒绝]
  tcp -->|超时| timeout[网络不通，连接超时]
  tcp -->|连上| hs{能否拿到证书?}
  hs -->|否| hsFail[协议或证书不符，握手失败]
  hs -->|是| pass[探测通过]
  pass --> note[过期、自签、主机名不匹配仍通过]
```

测试不写颁发者和时效。立即采集才按同一套握手规则刷新这些字段。失败行不得把空值写回实例。

### Linux、Unix 和本机执行器

```mermaid
flowchart TD
  start[脚本类目标]
  local{本机有在线执行器?}
  start --> local
  local -->|是| runLocal[本机执行通用测试脚本]
  runLocal --> localOk{本机成功?}
  localOk -->|是| localPass[探测通过，本机执行通道可用]
  localOk -->|否| sshCred{有 SSH 凭据?}
  sshCred -->|否| localFail[按本机失败原因归类]
  sshCred -->|是| ssh[SSH 执行通用测试脚本]
  local -->|否| ssh
  ssh --> sshOk{SSH 成功?}
  sshOk -->|是| credOk[凭据可用]
  sshOk -->|否| sshFail[按网络、认证或超时归类]
```

通用测试脚本由平台提供。测试不执行用户采集脚本，也不读取配置文件正文。AIX、HP-UX、HMC 使用能在该系统执行的通用脚本。主机配置文件只证明通道可用。

### Windows 脚本

Windows 测试通道跟该任务正式采集通道走。

```mermaid
flowchart TD
  start[Windows 脚本任务]
  formal{正式采集通道}
  start --> formal
  formal -->|社区主机、配置文件、IIS 等 SSH 对象| ssh[SSH 通用测试脚本]
  formal -->|自定义 Windows、Hyper-V、PC Windows、AD、Exchange| winrm[WinRM 通用测试脚本]
  ssh --> result[写回测试行]
  winrm --> result
```

### Redis、MongoDB 等服务凭据

```mermaid
flowchart TD
  start[带服务凭据的脚本库]
  host[先测主机通道]
  start --> host
  host --> hostOk{主机通道通过?}
  hostOk -->|否| hostFail[按主机通道失败归类]
  hostOk -->|是| svc[带服务凭据做一次最小访问]
  svc --> svcOk{服务凭据通过?}
  svcOk -->|是| pass[凭据可用]
  svcOk -->|否| svcFail[凭据不正确，服务凭据不正确]
```

只有 SSH 密码、没有服务凭据的对象，停在主机通道结果。

### IPMI 和网络设备配置文件

```mermaid
flowchart TD
  ipmi[IPMI 目标]
  session[建立 IPMI 会话]
  power[读取电源状态]
  ipmi --> session --> power
  power --> ipmiOk{结果}
  ipmiOk -->|读到| ipmiPass[凭据可用]
  ipmiOk -->|认证失败| ipmiAuth[凭据不正确]
  ipmiOk -->|权限不足| ipmiDeny[权限不足]
  ipmiOk -->|超时或连不上| ipmiNet[无响应或网络不通]

  cli[网络设备配置文件目标]
  login[按 SSH 或 Telnet 登录]
  enable{配置了 Enable 口令?}
  cli --> login --> enable
  enable -->|否| cliPass[凭据可用]
  enable -->|是| priv[提权]
  priv --> privOk{提权成功?}
  privOk -->|是| cliPass
  privOk -->|否| cliDeny[权限不足，Enable 未通过]
```

这两类测试都不拉完整清单，也不执行用户采集命令。

### 立即采集共用链路

指标类任务走 VictoriaMetrics。主机配置文件和网络配置文件走 NATS 回传，不进 VictoriaMetrics。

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
  Node->>SG: 正式采集入口
  SG-->>Node: 接纳
  Node-->>CMDB: 指令下发完成
  SG->>SG: 完整采集
  alt 全部目标失败或不可达
    SG->>CMDB: 采集进度失败，带原因码
    Note over CMDB: 停在资源采集，不上报，不同步
  else 至少一个目标成功
    SG->>CMDB: 采集进度，成功数和失败数
    alt 指标类
      SG->>VM: 发布成功行和完成标记
      CMDB->>VM: 读取这一轮
      CMDB->>CMDB: 只写入成功行
    else 配置文件
      SG->>CMDB: NATS 送回采集结果
      CMDB->>CMDB: 落库成功行
    end
    Note over CMDB: 有失败目标则本轮记失败，失败实例保持原值
  end
```

测试通过不代替这一轮采集。行失败保持失败状态，目标成功不得覆盖行失败。

### 立即采集结果怎么停

```mermaid
flowchart TD
  done[这一轮采集结束]
  allFail{全部目标失败或不可达?}
  done --> allFail
  allFail -->|是| stopCollect[停在资源采集]
  stopCollect --> showFail[进度写失败、成功 0、未完成数和原因]
  allFail -->|否| upload[成功目标继续上报和同步]
  upload --> partial{有失败目标?}
  partial -->|否| finish[执行完成]
  partial -->|是| keep[失败目标保持原值]
  keep --> runFail[本轮记失败，进度写成功数、失败数和逐目标原因]
```

### 返回原列表

```mermaid
flowchart TD
  list[列表地址带 plugin 或 view，以及 name、exec_status、page]
  open[进入进度页，带上 from]
  back[点击返回]
  list --> open --> back
  back --> valid{from 是本站采集列表地址?}
  valid -->|是| restore[打开 from，恢复插件或全部任务和筛选]
  valid -->|否| catalog[回到插件总览]
```

测试抽屉和任务详情抽屉不换页。从任务详情进入进度页时，`from` 不含 `taskId`，返回后不重新打开详情。

## Implementation Decisions

### 范围

- 测试只针对已保存任务。权限与立即采集相同。未保存表单不进入本能力。页面已有的 PC 未落库连接测试保持原样。
- 范围内：社区版和企业版对象树上的已保存配置采集任务，以及自定义插件任务。K8s 和 IP 发现除外。K8s 继续拒绝立即采集。
- 范围判断同时看 `task_type` 和 `custom_plugin_pk`。自定义插件即使目标模型是 MySQL，也按自定义脚本测试，不走 MySQL 协议探测。
- 物理服务器的 SSH、IPMI、Redfish 共用 `physcial_server`，范围和探测再看采集协议。
- 对象不在范围内时，页面不显示测试，接口拒绝且不连接。
- 测试与立即采集、周期采集互斥。测试不写实例，不改启用状态、采集状态、凭据冷冻和凭据亲和。保存、启用、立即采集都不要求测试先通过。
- 测试继续走采集节点上的临时 `telegraf --once`，探测结果仍由 NATS 送回。不为没有探测的采集器另写一套测试客户端。

### 探测

测试调用该采集器的最小探测。已有真实探测的对象继续用现有探测。缺少探测的对象补上，不把「不能测」当作产品结果。

| 通道 | 测试做什么 | 通过说明什么 |
|---|---|---|
| 已有真实探测 | 继续调用现有探测 | 该协议登录或最小读取成功 |
| PG 兼容协议库 | 复用 PostgreSQL 的登录和版本读取 | 数据库账号可用 |
| MySQL 兼容协议库 | 登录后做一次最小版本读取 | 数据库账号可用 |
| 其他协议库 | 登录后做一次最小读取 | 数据库账号可用 |
| 云、虚拟化、存储 API | 登录，或读一次身份、集群或系统信息 | API 账号可用 |
| REST 中间件 | 健康检查或登录 | 接口账号可用 |
| SNMP | 沿用现有最小 SNMP GET | 团体名或 SNMP 账号可用 |
| Redfish | 沿用现有根路径读取 | 管理口账号可用 |
| Linux / Unix 脚本 | SSH 或本机执行通用测试脚本 | 执行通道和主机凭据可用 |
| Windows 脚本 | 按正式采集通道执行通用测试脚本 | 该任务实际通道可用 |
| 带服务凭据的脚本库 | 先测主机通道，再带服务凭据做一次最小访问 | 主机账号和服务账号都可用 |
| 无登录对象 | 每个目标一行，真正探测 | 该目标当前可采集 |

脚本规则：

- Linux 通用测试脚本证明网络和主机凭据。Windows 通用测试脚本按该任务正式采集通道执行。社区主机、主机配置文件、IIS 等正式采集走 SSH 的对象，测试也走 SSH。自定义 Windows、Hyper-V、PC 的 Windows、AD、Exchange 走 WinRM。
- 本机有在线执行器时，测试实际执行通用脚本。本机失败且任务有 SSH 凭据时，再按正式采集同样的 SSH 回退。本机成功只说明本机执行通道可用，不表示 SSH 凭据已经测过。
- 自定义插件不执行用户脚本。Linux 和 Windows 自定义插件分别用对应的通用测试脚本。
- 主机配置文件测试只证明通道可用。文件是否存在留给立即采集。
- Redis、MongoDB 以及以后同样带服务凭据的对象，主机通道通过后，再用服务凭据做一次最小访问。只有 SSH 密码的 Elasticsearch、HBase 和多数中间件，只测主机通道。
- AIX、HP-UX、HMC 的通用脚本必须能在该系统上执行。

无登录和几类原先没有探测的对象：

| 对象 | 测试做什么 | 通过 | 失败 |
|---|---|---|---|
| SSL 证书 | 每个域名一行，默认 443 做真实 TLS 握手。不校验证书链和主机名 | 拿到证书。过期、自签、主机名不匹配仍通过 | 域名缺失、解析失败、连接拒绝、连接超时、握手失败 |
| Dell Unity | 管理 API 读一次系统信息 | 系统信息可读 | 401 为凭据不正确，403 为权限不足，超时或连不上为网络不通，证书或协议不符单独归类 |
| IPMI | 建立会话后读取电源状态 | 电源状态可读 | 超时、认证失败、连不上、权限不足分开 |
| 网络设备配置文件 | 按任务的 SSH 或 Telnet 登录。配置了 enable 口令时做到提权 | 登录成功，需要提权时提权成功 | 连不上、登录失败、Enable 未通过、对端不是预期 CLI |
| Oracle 协议采集 | 若存在已保存任务，登录后做一次最小版本读取 | 数据库账号可用 | 按协议库区分网络、鉴权、超时 |

SSL 测试不写颁发者和时效，也不因为没有登录凭据而记「凭据未配置」后直接结束。网络设备配置文件测试不执行用户采集命令，不回传配置正文。Dell Unity 不拉存储池、磁盘、卷和端口。IPMI 不拉完整清单。采集工具里原有的 SNMP、IPMI 诊断保持原样，已保存任务另外提供列表上的测试。

企业版按同一套通道规则补探测：

| 企业版类别 | 对象例子 | 测试做什么 |
|---|---|---|
| PG 兼容协议库 | HighGo、Kingbase、openGauss、Vastbase、Greenplum | 复用 PostgreSQL 探测 |
| MySQL 兼容协议库 | OceanBase、TDSQL、GBase 8a | 登录后做一次最小版本读取 |
| 其他协议库 | SAP HANA、IRIS、Couchbase、TongRDS | 登录或健康检查 |
| REST 中间件 | Nacos、Ambari | 健康检查或登录 |
| 云和虚拟化 API | AWS、Azure、OpenStack、ZStack、深信服、Nutanix 等 | 登录或读一次账号、集群身份 |
| 存储 API | PowerStore、Pure、IBM Storwize、HPE 3PAR 等 | 读一次系统信息 |
| SNMP 存储和安全设备 | 宏杉、磁带库、安全设备 | 复用 SNMP 最小 GET |
| Redfish | 服务器 BMC | 复用 Redfish 根路径读取 |
| Linux JOB | 达梦脚本、TiDB、DB2、IBM MQ、国产 Linux 等 | Linux 通用测试脚本。有服务凭据的再加服务探测 |
| Windows JOB | PC 的 Windows、AD、Exchange | WinRM 通用测试脚本 |
| PC 的 macOS | PC 发现 | SSH 通用测试脚本 |
| AIX、HP-UX、HMC | 主机类 JOB | SSH 通用测试脚本 |

### 立即采集失败上浮

立即采集仍做完整采集、上报和写入。测试通过不代替这一轮采集。

- 一个目标的业务行全部失败时，该目标记失败，并带稳定原因码。
- 部分行失败时，失败行保持失败状态。发布时目标成功不得覆盖行上的失败状态。
- CMDB 同步跳过失败行。失败行不得把空的颁发者、时间或其他业务字段写回实例。
- 全部目标失败或不可达时，本轮停在资源采集，不上报，不同步。进度写失败、成功 0、未完成数量和原因码。
- 一部分目标失败时，成功目标继续上报和同步，失败目标保持原值，本轮运行记失败。进度同时写成功数、失败数，以及每个失败目标的原因。失败目标列表有上限，超出部分只保留数量。
- 全部成功时，继续上报和同步。
- 配置文件这类直接回传的任务同样适用。采集失败停在资源采集，失败内容不写成新版本。
- 进度日志只写稳定原因码和固定中文，不写异常正文、口令或采集正文。同一原因可以合并成一句。多种原因时按目标列出。

### 共用原因码

测试抽屉和立即采集进度共用目标结论和说明。指令下发、完成标记、同步失败这些运行阶段码留在立即采集，不进测试抽屉。

结论：

| 结论 | 中文 | 什么时候用 |
|---|---|---|
| `credential_ok` | 凭据可用 | 用了凭据，并且凭据通过。Redis、MongoDB 要主机通道和服务凭据都通过 |
| `probe_ok` | 探测通过 | 没有登录。SSL 握手按现有规则通过 |
| `pending` | 测试中 | 这一行还没结束 |
| `network_unreachable` | 网络不通 | 解析失败、连接超时、连接被拒绝、没有路由 |
| `not_tested` | 凭据未测 | 该目标已确认网络不通或被限流，这条凭据没有发起连接 |
| `credential_rejected` | 凭据不正确 | 对端明确拒绝身份 |
| `permission_denied` | 权限不足 | 身份被接受，但权限不够 |
| `no_response` | 无响应 | 连通性函数明确返回无回包且没有认证错误 |
| `protocol_or_tls` | 协议或证书不符 | 端口通了但不是预期协议，或握手失败 |
| `service_unavailable` | 服务不可用 | 连上之后服务声明不可用，且不是认证失败 |
| `rate_limited` | 请求被限流 | 对端明确限流 |
| `unsupported` | 不能测 | 该采集器的探测尚未交付 |
| `probe_error` | 探测异常 | 抛错或无法形成一次连接，且不能归入上表 |
| `system_error` | 系统错误 | 插件或回程出现系统错误 |
| `no_credential` | 凭据未配置 | 该目标没有生效凭据。SSL 这类无登录对象不走这一条 |

测试成功计数包含 `credential_ok` 和 `probe_ok`。`pending` 和 `not_tested` 不计入失败。

说明继续使用现有码，包括连接被拒绝、连接超时、解析失败、密码不正确、认证失败。新增这些说明：

| 说明码 | 中文 | 归到哪个结论 |
|---|---|---|
| `domain_missing` | 域名缺失 | 探测异常 |
| `tls_handshake_failed` | 握手失败 | 协议或证书不符 |
| `service_credential_rejected` | 服务凭据不正确 | 凭据不正确 |
| `enable_rejected` | Enable 未通过 | 权限不足 |
| `local_channel_ok` | 本机执行通道可用 | 探测通过 |

本机执行器跑通时，结论是探测通过，说明是「本机执行通道可用」。本机失败后改走 SSH 并且 SSH 通过，结论才是凭据可用。

阿里云、腾讯云、华为云不再对用户显示厂商专用连接失败码。能区分时归进现有说明：认证失败、连接超时、解析失败、连接被拒绝、权限不足、限流。区分不了时用「服务不可用」。

测试「说明」列和立即采集进度里的原因查同一张中文表。表里没有的码显示「未能判定具体原因」。说明列不留白，也不显示异常原文。没有说明码时，说明保持为空。

立即采集进度在全部失败时写这句原因，加上成功数和未完成数。多种原因时，每个失败目标一行，行内中文与测试抽屉相同。

### 返回原列表

- 任务列表把当前视图写进现有查询参数。进入某个插件时仍用 `plugin` 和 `category`。全部任务仍用 `view=tasks`。
- 列表另外写入当时的筛选。空白和默认值不写：`name` 为任务关键字，`exec_status` 为采集状态，`page` 为当前页，`page_size` 为每页条数。第 1 页和每页 20 条省略。
- 改关键字、状态或翻页时替换当前列表地址。
- 从列表或任务详情进入进度页时，地址带上 `from`，值是当时的列表地址，并且不含 `taskId`。返回按这个地址打开列表，不重新打开任务详情。
- `from` 只接受本站配置采集列表路径。别的地址忽略。进度页直接打开、没有合法 `from` 时，返回插件总览。刷新进度页后，`from` 仍在。
- 列表按地址恢复插件列表或全部任务，再填回关键字、采集状态、页码和每页条数，然后按这组条件重新查询。查询结果为空时，筛选条件仍留在页面上。列显示设置不放进地址。
- 测试抽屉和任务详情抽屉不换页。关掉后筛选保持原样。

### 页面

- 范围内任务的操作列显示「测试」。「测试情况」列显示「查看」。范围外任务不显示测试，测试情况为 —。
- 测试抽屉的列仍是目标、凭据、结论、说明。无登录对象的凭据列为空。
- 立即采集进度页的返回使用上一节的 `from`。五步名称和阶段推进保持现有立即采集规格，只改失败停靠点和原因展示。

## Testing Decisions

只测外部可观察行为。不把插件内部调用顺序、临时配置文件名或前端组件内部状态当契约。

单元测试和链路测试都要有。单元测试证明规则和边界。链路测试证明探测、采集、回程和结果处理走通。单元测试通过不能代替链路测试。有真实目标时优先真实跑。没有真实目标时，该条降级为 mock，只要求链路正常。

测试缝沿用现有入口：

- CMDB 测试发起和最近一次结果读取。
- Stargazer 的测试模式和插件探测。
- 立即采集运行记录、进度回程和 CMDB 同步。
- 列表地址和进度页返回。

优先对照现有连通性测试、立即采集进度、SSL 本地握手夹具的测试写法。期望值使用独立字面量，例如结论 `probe_ok`、说明码 `tls_handshake_failed`。日志和回程断言口令、密钥、证书正文和异常原文不出现。

### 单元测试

单元测试在开发机或 CI 跑。节点、Stargazer、NATS、VictoriaMetrics 和外部目标用替身或本地夹具。SSL 用本地证书夹具，不依赖公网站点。

现有用例里，主机、Redis、Dell Unity、网络设备配置文件、物理服务器 IPMI 仍被当成范围外。实施后这些断言改为范围内可发起测试。K8s 和 IP 发现继续拒绝，并且不连接。

| 层 | 覆盖什么 | 对照 |
|---|---|---|
| CMDB 接口 | 范围内任务能发起测试。范围外返回拒绝且不连节点。自定义插件按 `task_type` 和 `custom_plugin_pk` 判断。物理服务器按采集协议分流。测试不改启用和采集状态，结果里没有口令 | 现有连通性测试接口用例 |
| CMDB 范围 | 社区版和企业版对象树上除 K8s、IP 发现外的已保存任务都在范围内。K8s、IP 发现不显示测试 | 现有范围拒绝用例，改掉过期名单 |
| Stargazer 模式 | 测试模式只探测，不调用完整采集，不发布采集结果，不写凭据冷冻和亲和 | 现有测试模式用例 |
| 插件探测 | 每个新增或改过的探测只做最小读取。协议库读版本。存储读系统信息。IPMI 读电源状态。网络配置文件登录并在需要时提权。脚本跑通用测试脚本，不跑用户脚本 | 现有 MySQL、NetApp、Hyper-V 探测用例 |
| SSL 探测 | 空域名、解析失败、连接拒绝、连接超时、握手失败分开。拿到证书即通过。过期、自签、主机名不匹配仍通过。有域名不再直接返回通过 | 现有 SSL 插件用例和本地证书夹具 |
| 脚本通道 | 本机执行器实际跑通用脚本。本机成功记「本机执行通道可用」。本机失败且有 SSH 凭据时回退 SSH。Windows 通道跟正式采集走。Redis、MongoDB 在主机通道后再测服务凭据 | 现有脚本执行和 Hyper-V 探测用例 |
| 原因码 | 结论和说明码映射到固定中文。缺翻译显示「未能判定具体原因」。云厂商失败不再露出未翻译的连接失败码。测试抽屉和立即采集进度用同一句中文 | 现有进度文案和测试抽屉用例 |
| 立即采集失败 | 行失败保持失败。目标成功不能覆盖行失败。失败行不把空字段写回实例。全部失败或不可达停在资源采集。部分失败时成功行写入，失败行保持原值，本轮记失败 | 现有立即采集进度和同步用例 |
| 页面 | 范围内显示测试。返回使用 `from`。列表从地址恢复关键字、采集状态和页码。非法 `from` 回到插件总览。测试抽屉关闭后筛选不变 | 现有立即采集进度页和列表规则用例 |

单元测试至少覆盖这些断言：

- 自定义插件目标模型是 MySQL 时，不走 MySQL 协议探测。
- SSL 无登录凭据时，不记「凭据未配置」后直接结束。每个域名一行。
- Redis 主机通道通过、服务密码错误时，结论是凭据不正确，说明是服务凭据不正确。
- 网络设备配置文件测试不执行用户采集命令，不回传配置正文。
- 全部目标不可达时，立即采集停在资源采集，错误不是「完成标记没有写入」。
- 进度页返回后，插件、关键字、采集状态、页码与进入前一致。

### 链路测试

有真实目标时，在可连通的实验环境或现网只读窗口执行。没有真实目标时，用 mock 脚本输出、协议响应或采集回传跑同一条调用链路。链路正常指：测试探测返回稳定结论；立即采集完成采集、解析和回传；失败时停在对应阶段并保留原因。mock 通过不证明客户侧真实字段。采集契约失败不能记为通过。2026-12-23 确认：采集未实现的插件本轮不管；`f5` `manageone` `mssql` `hwcloud` `volcengine` `azure` `azurelocal` `azurelocal_cmdb` `hyperv` 本轮不再测试，也不再作为本需求收口条件。

每条链路记录：对象、目标或 mock、动作、结论、是否写 CMDB。不记录口令、密钥和证书正文。证据写到 `docs/validation/`。既没有真实目标、也没有 mock 的类型记未执行。

每一种通道至少跑通一条链路。同一通道下的企业版对象，有目标或 mock 时补一条。采集尚未实现的对象本轮不管。

| 编号 | 类型 | 动作 | 通过标准 |
|---|---|---|---|
| R1 | 协议库，例如 MySQL | 正确密码测试；错误密码测试；目标不可达测试 | 三次分别看到凭据可用、凭据不正确、网络不通或无响应。测试前后实例和采集状态不变 |
| R2 | 云或虚拟化 API | 正确账号测试；错误密钥测试 | 正确账号凭据可用。错误密钥显示认证失败，不显示未翻译的厂商连接失败码 |
| R3 | 存储 API，例如 Dell Unity 或 NetApp | 正确账号测试；错误密码测试 | 正确账号能读到系统或集群信息。错误密码为凭据不正确。测试不改存储实例清单 |
| R4 | SNMP | 正确团体名测试；错误团体名测试 | 正确时凭据可用。错误时能区分无响应或凭据不正确 |
| R5 | Redfish | 正确 BMC 账号测试；错误密码测试 | 正确时凭据可用。错误时凭据不正确 |
| R6 | IPMI | 正确账号测试；错误密码测试；管理口不可达 | 正确时能读到电源状态。失败原因能分开认证、超时或连不上 |
| R7 | SSL | 正确域名测试；错误域名测试；若环境有过期或自签证书再测一条 | 正确域名结论是探测通过。错误域名能看到解析、连接或握手失败。过期或自签仍通过。测试不改颁发者和时效 |
| R8 | Linux 脚本，例如主机 | 正确 SSH 测试；错误密码测试 | 正确时凭据可用。错误时凭据不正确。测试不写主机实例 |
| R9 | 本机执行器 | 目标上有在线执行器时做一次测试 | 本机成功时结论是探测通过，说明是本机执行通道可用 |
| R10 | Windows WinRM，例如 Hyper-V、AD 或 Exchange | 正确账号测试；错误密码测试 | 走 WinRM，不改走 SSH。正确时凭据可用 |
| R11 | Redis 或 MongoDB | 主机通、服务密码错；主机和服务都正确 | 服务密码错时说明是服务凭据不正确。都正确时凭据可用 |
| R12 | 自定义插件 | Linux 自定义插件测试；若有 Windows 自定义插件再测一条 | 走通用测试脚本。用户脚本没有被执行。采集状态不变 |
| R13 | 主机配置文件 | 通道正确时测试 | 凭据可用。测试不取回文件正文 |
| R14 | 网络设备配置文件 | 正确登录测试；错误密码测试；若配置了 Enable 再测错误 Enable | 登录成功且需要时提权成功才算凭据可用。Enable 失败为权限不足。不回传配置正文 |
| R15 | 立即采集，SSL 错误域名 | 先记下实例原颁发者和时效，再立即采集 | 停在资源采集。页面看到解析、连接或握手失败。颁发者和时效保持原值 |
| R16 | 立即采集，SSL 一成一败 | 两个域名，一个正确一个错误 | 正确域名更新。错误域名保持原值。进度有成功数、失败数和失败域名原因。本轮记失败 |
| R17 | 立即采集，全部不可达 | 目标全部不可达后立即采集 | 停在资源采集。页面不显示「采集已结束，但完成标记没有写入」 |
| R18 | 立即采集，协议库错误密码 | MySQL 错误密码后立即采集 | 停在资源采集，原因与测试抽屉同一句中文 |
| R19 | 返回列表 | 在某个插件下搜索、筛选并翻到第 2 页，进入立即采集后返回 | 仍是该插件第 2 页，关键字和状态都在 |
| R20 | 返回列表，任务详情 | 从任务详情进入进度页后返回 | 回到原列表和筛选，详情抽屉不自动打开 |
| R21 | 互斥 | 测试进行中点立即采集；立即采集进行中点测试 | 第二次动作被拒绝。已有测试记录或运行记录保持不变 |

链路测试不替代单元测试。R1 到 R14 证明测试链路。R15 到 R18 证明立即采集失败闭环。R19 到 R21 证明返回和互斥。没有真实目标时，R1 到 R18 可用 mock 证明链路。R19 到 R21 仍要看到返回地址和互斥结果。

### 收口

单元测试收口时，相关 server、Stargazer 和 web 用例都要绿。链路测试按上表执行，并把结果写入 `docs/validation/`。没有真实目标的条目用 mock 结果收口。尚未执行、以及未通过的 R 条目，规格不能据此改成已实施完成。采集未实现和上述 9 个 mock 未通插件不再挡住本轮收口。

建议命令：

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/cmdb/tests/test_collect_access_check.py apps/cmdb/tests/test_immediate_collection_views.py --no-cov
cd agents/stargazer && uv run pytest tests/test_access_check_mode.py tests/test_access_check_plugins.py tests/test_ssl_cer_info.py --no-cov
cd web && pnpm exec vitest run "src/app/cmdb/(pages)/assetManage/autoDiscovery/collection/profess/__tests__/immediateCollectionActions.test.ts" "src/app/cmdb/(pages)/assetManage/autoDiscovery/collection/profess/components/__tests__/immediateCollectionRun.test.tsx"
```

本地有 PostgreSQL 测试库时，server 用例改连该库。合并前再跑与改动范围匹配的门禁。

## Out of Scope

- K8s 测试和 K8s 立即采集。
- IP 发现测试。
- 未保存表单试连。PC 未落库连接测试保持原样。
- 测试历史、导出、告警、定时测试、取消进行中的测试。
- 测试时执行用户自定义脚本，或拉取完整清单。
- 改变 SSL 的成功规则。过期、自签、主机名不匹配仍然成功。
- 非 443 端口、独立 SNI、证书正文采集。
- 为测试另写一套与正式采集通道不同的客户端。
- 对外 OpenAPI。
- 业务监控采集插件的测试按钮。
- 把运行阶段码写进测试抽屉。

## Further Notes

- 本文状态是 `done`。实现和单元测试已落地。2026-12-23 起，没有真实目标的链路按 mock 收口，只要求链路正常。同日确认：采集未实现不管，9 个 mock 未通插件不再测试。R1 到 R21 已通过。R6、R10、R16 的隔离复测见当日闭环报告。相关单测：Stargazer 232 passed，CMDB 290 passed，web 25 passed。全量仍以 2026-12-22 的 Stargazer 162、CMDB 123、web 23 为准。
- 连通性测试规格第 1.3 节的对象锁定以本文为准。立即采集规格里「返回列表」和「全部不可达停在数据上报」以本文的失败上浮和返回规则为准。
- 长期能力见 `specs/capabilities/cmdb-collection-test.md`。验证记录见 `docs/validation/cmdb-collection-test-closed-loop-2026-12-22.md`、`docs/validation/cmdb-collection-test-closed-loop-2026-12-23.md`、`docs/validation/cmdb-collection-plugin-test-results-2026-12-22.md` 和 `docs/validation/cmdb-collection-test-session-summary-2026-12-23.md`。
- SSL 成功规则继续遵守 `docs/design/product-decisions/cmdb-ssl-certificate-collection.md`。
- 无真实目标时用 mock 证明链路，见 `docs/design/product-decisions/cmdb-collection-test-mock-chain.md`。

