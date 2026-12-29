# 补丁管理 · 产品能力

补丁管理面向需要持续识别、评估和治理主机补丁风险的运维团队，形成“补丁源接入 → 补丁入库 → 主机纳管 → 基线绑定 → 合规评估 → 风险治理 → 结果验证”的闭环。本文件只描述当前代码已实现的产品能力。

相关架构：[[patch-management-architecture.md#模块职责]]

对应功能清单：[[patch-management-function-list.md#二、功能清单]]

## 产品入口

### 首页

首页集中展示纳管主机、评估覆盖率（按已绑定基线主机统计）、合规情况、待治理风险和异常数量，并提供合规分布、最近任务及高频风险概览。用户可从首页发起一次覆盖全部纳管主机的即时评估。

> 证据来源：web/src/app/patch-manager/(pages)/home/page.tsx:103-143，web/src/app/patch-manager/(pages)/home/page.tsx:201-313　|　同步基线：d2769559　|　【已实现】

对应功能清单：[[patch-management-function-list.md#1. 首页与评估概览]]

相关架构：[[patch-management-architecture.md#接口契约]]

### 风险治理

用户可从补丁、主机或基线三个视角查看当前有效风险，按条件筛选并查看影响范围、严重程度、合规状态和治理状态。逐项评估生成满足、缺失、未知和不适用。不适用来自 Windows 产品、Build、架构不匹配，或带 .NET 标记的手工包与主机 Release 不匹配。只有已确认缺失且仍有效的要求进入风险，未知或不适用不被扩展为风险。选定风险后可安排立即修复或执行窗口，并为待重启主机创建重启窗口。

执行记录保留任务进度、主机级阶段、风险项和日志，支持取消尚未下发的主机操作，以及对失败、未知或未满足的主机重新执行。超时信息以实时状态投影展示，安装或重启超时先进入只读核验，避免重复下发可能已生效的操作；历史陈旧记录可经人工触发的对账收敛，不会自动重跑。

用户可导出当前页已加载数据，或导出勾选的聚合风险项。导出工作簿包含汇总与明细：汇总中的“查看明细”可跳转至该项首条明细，并在不同语言及名称含引号时仍可正常跳转。界面按钮当前显示“导出全部”，但实际范围为当前页已加载数据而非全量风险，按钮名称与范围的一致性【待确认】。

> 证据来源：server/apps/patch_mgmt/services/risk_service.py:299-333；server/apps/patch_mgmt/services/execution_record_service.py:211-264；server/apps/patch_mgmt/services/governance_convergence.py:47-113,139-234；web/src/app/patch-manager/(pages)/risk-pending/page.tsx:141-167,578-680,771-776；web/src/app/patch-manager/utils/worksheet-hyperlink.ts:1-10　|　同步基线：b98b782a7　|　【已实现/待确认】

对应功能清单：[[patch-management-function-list.md#6. 风险治理]]

相关架构：[[patch-management-architecture.md#治理数据流]]

### 补丁库

补丁库统一维护 Windows 与 Linux 补丁，支持检索、查看、新增、编辑和删除。Windows 补丁可以上传或替换安装包；从补丁源同步时，用户可先预览候选项，再选择需要入库的补丁并调整严重级别。

被基线引用或正在治理的补丁不可删除，避免治理依据在执行期间发生漂移。

> 证据来源：server/apps/patch_mgmt/views/patch.py:38-135，server/apps/patch_mgmt/views/patch_source.py:197-281，web/src/app/patch-manager/(pages)/library/page.tsx:251-328，web/src/app/patch-manager/(pages)/library/page.tsx:344-749　|　同步基线：d2769559　|　【已实现】

对应功能清单：[[patch-management-function-list.md#3. 补丁库]]

相关架构：[[patch-management-architecture.md#组件与职责]]

### 基线管理

用户可分别为 Windows 或 Linux 创建补丁基线，向基线添加补丁要求并绑定主机。一台主机同时最多绑定一个基线；重新绑定时以新基线为准。

基线要求或主机绑定发生变化后，旧评估结果失效，相关主机回到待评估状态。基线无补丁要求或未绑定主机时不能发起评估；存在进行中的治理任务时不能修改基线。

> 证据来源：server/apps/patch_mgmt/models/baseline.py:10-16，server/apps/patch_mgmt/models/baseline.py:73-118，server/apps/patch_mgmt/views/baseline.py:71-330　|　同步基线：d2769559　|　【已实现】

对应功能清单：[[patch-management-function-list.md#5. 基线管理]]

相关架构：[[patch-management-architecture.md#数据与状态]]

### 目标管理

用户可手工录入 Windows 或 Linux 主机，也可从节点管理批量纳入主机。目标列表展示操作系统、架构、来源、连通性、当前基线和最近合规状态，并支持编辑、删除、连通性检测及跳转查看主机风险。

连接信息变化后，系统会重新确认连通性，避免沿用旧连接结果。

> 证据来源：server/apps/patch_mgmt/views/patch_target.py:57-196，web/src/app/patch-manager/(pages)/target/page.tsx:412-666，web/src/app/patch-manager/(pages)/target/page.tsx:748-759　|　同步基线：d2769559　|　【已实现】

对应功能清单：[[patch-management-function-list.md#4. 目标管理]]

相关架构：[[patch-management-architecture.md#执行拓扑]]

### 设置

设置页维护补丁源和全局评估周期。补丁源支持新增、编辑、删除、启停和连通性检测；当前支持 Windows 更新服务以及 Linux 的三类主流软件源。自定义补丁源创建时会归属到当前可信团队，同步和查看均按该归属校验。同步候选预览和选择入库在补丁库完成。

周期评估可启停，并可按小时、每日或每周安排；调度时区取用户 IANA 时区，并可按规则发送周期评估通知。关闭周期评估不影响用户手工发起评估。

同一页可以启用 Windows 离线目录。启用后，手工评估、周期评估和安装后验证都使用已上传的 `Wsusscn2.cab`，不再连接目标机当前的在线更新服务；关闭后恢复在线搜索。平台不自动下载或刷新这份目录。选择新文件只留在页面上，点保存设置时和周期、通知、开关一次提交；保存成功才整份替换，保存失败时目录和其余设置都保持原样。已有目录时只显示文件行，叉掉只是重新选择，不删除已保存目录。启用但没有可用目录、也没有本次选中的文件时不能保存；评估时目录缺失则该主机失败，不回退到在线搜索。

> 证据来源：server/apps/patch_mgmt/models/scan_setting.py:33-41，server/apps/patch_mgmt/views/scan_setting.py:24-40　|　同步基线：61bace9f　|　【已实现】

对应功能清单：[[patch-management-function-list.md#2. 补丁源]]、[[patch-management-function-list.md#8. 周期评估设置]]

相关架构：[[patch-management-architecture.md#组件与职责]]

## 核心业务流程

1. 管理员配置补丁源并验证连通性。
2. 管理员预览同步候选项，将需要治理的补丁纳入补丁库。
3. 管理员纳管目标主机并确认连接可用。
4. 管理员建立补丁基线、添加补丁要求并绑定主机。
5. 系统按手工触发或周期安排执行合规评估。
6. 用户从风险视图选择风险项，安排安装和可选的重启策略。
7. 系统记录每台主机的执行阶段；完成后再次验证并刷新合规结果。

> 证据来源：server/apps/patch_mgmt/models/governance.py:13-65，server/apps/patch_mgmt/tasks.py:65-199，server/apps/patch_mgmt/tasks.py:454-578　|　同步基线：d2769559　|　【已实现】

## 业务规则与边界

- 风险基于当前有效的“主机—基线”评估状态；存在逐要求合规快照时，以快照判断具体补丁风险。未配置、待评估或已失效的结果不作为当前风险。无法识别且尚未确认的要求不进入风险；用户确认需要安装后按缺失进入待修复，确认不安装后记为已确认不安装。确认安装后的复评若仍无法识别，该项离开风险并回到待确认。
- 风险可见性受主机、补丁和基线三类数据范围交集约束；治理提交复核所选主机与补丁权限，并校验补丁属于主机当前基线。
- 立即治理时，同一主机不能并发进入多个活动任务；执行窗口内的任务按窗口约束等待执行。
- 重启只面向处于待重启状态的主机，并要求明确执行窗口。
- 即时或周期评估任务可覆盖纳管目标，但只有已绑定基线的目标产生合规结果并刷新风险。
- Windows 评估会识别已安装的替代 KB：从 Windows 更新服务同步到的替代关系，以及离线目录中的替代关系，都会作为可满足要求的候选。后续补丁已安装时，原要求记为满足；后续补丁未安装时，原要求记为缺失，并提示安装后续补丁。目录产品、Build 或架构对不上时，结果是不适用。带 .NET 标记的手工包还会对照主机 Release，不一致同样是不适用，并且先于 WUA 报出的缺失。
- Windows 要求无法确认安装、适用或替代时，合规详情给出主机系统、补丁适用范围、已知替代 KB、已安装 KB 和微软更新目录核对步骤，由用户确认是否安装。评估仍无法识别时可以改确认结果。确认需要安装前必须已有手工安装包；没有文件的 Windows 补丁可以在补丁库补传。确认安装后的复评若仍无法识别，该项回到待确认，并保留本次安装记录。
- 手工 Windows 包必须是微软签名的更新，且包内 KB 与补丁记录一致。上传时拒绝不合格的包，安装前再查一次，不通过则不下发。
- 当前不承诺漏洞情报检索、自动发现任意第三方补丁源，或支持 Windows 更新服务及三类 Linux 软件源以外的同步协议。

> 证据来源：server/apps/patch_mgmt/services/wsus_sync.py:343-365，server/apps/patch_mgmt/services/assess_parsers.py:240-250，server/apps/patch_mgmt/services/assess_parsers.py:288-317，server/apps/patch_mgmt/services/compliance_evaluator.py:142-198　|　同步基线：d2769559　|　【已实现/待确认】
