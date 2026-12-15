# 自定义模型指纹 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans，按任务顺序 TDD 实现。步骤用 `- [ ]`。

**Goal:** 自定义 CMDB 模型可以配置端口指纹和进程指纹；命中按模型上的一份字段映射写入属性；实例名不参与身份，进程命中不把已有端口行拆成第二条。

**Architecture:** 指纹目标从内置类型表改为已有 CMDB 模型。`host` / `port` / `process` 的属性映射和实例名模板按模型存一份。Stargazer 进程命中把命令行放进 snapshot。Server 收到端口为 `0` 的进程命中时，升级同模型同 IP 的已有端口行，不新建、不改端口和实例名。内置模型写入仍走 `mapping_row_from_hit`。

**Tech Stack:** Django ORM、DRF、Stargazer asyncio 扫描编排、Next.js、Ant Design。

规格：`specs/changes/cmdb-scan-custom-model-fingerprint/spec.md`

---

## File Structure

| 文件 | 职责 |
|---|---|
| `agents/stargazer/core/scan/process_match.py` | 进程命中带回匹配到的命令行 |
| `agents/stargazer/core/scan/orchestrator.py` | 进程事件 snapshot 写入 `process` |
| `server/apps/cmdb/services/scan_credential_result_service.py` | 端口为 0 的进程命中并入已有行，保留端口和实例名 |
| `server/apps/cmdb/models/collect_model.py` | 模型级映射与实例名模板 |
| `server/apps/cmdb/services/process_fingerprint.py` | 放开非内置 `target_type` |
| `server/apps/cmdb/services/scan_write_ci_service.py` | 自定义模型按映射写属性 |
| `web/.../featureLibrary/fingerprintTargets.ts` | 模型选择改为 CMDB 模型，映射表单 |

## Task 1: 进程命令行与身份合并

**Files:**
- Modify: `agents/stargazer/core/scan/process_match.py`
- Modify: `agents/stargazer/core/scan/orchestrator.py`
- Modify: `server/apps/cmdb/services/scan_credential_result_service.py`
- Test: `agents/stargazer/tests/test_scan_scheduler.py`
- Test: `server/apps/cmdb/tests/test_scan_credential_event_nats.py`

- [x] 进程匹配结果带上命中的命令行，进程事件 snapshot 含 `process`
- [x] 同模型同 IP 已有端口行时，端口为 0 的进程命中不新建行；多条端口行都升级；已有 `inst_name` 不被覆盖
- [x] 没有端口行时仍只创建一行端口为 0 的进程命中

## Task 2: 模型级映射

**Files:**
- Modify: `server/apps/cmdb/models/collect_model.py`
- Create: migration
- Test: `server/apps/cmdb/tests/test_process_fingerprint.py`

- [x] 一个模型一份 `host` / `port` / `process` 映射和实例名模板
- [x] 同一属性被两个 key 占用时拒绝保存
- [x] 内置模型拒绝写入用户映射
- [x] 进程指纹接受非内置且已存在的模型 ID

## Task 3: 自定义模型写入

**Files:**
- Modify: `server/apps/cmdb/services/scan_write_ci_service.py`
- Test: `server/apps/cmdb/tests/test_scan_write_ci_service.py`

- [x] 非内置模型按映射写属性，未映射 key 不出现
- [x] 并入已有行时不重算实例名
- [x] 内置 MySQL 写入字段与变更前一致

## Task 4: 特征库界面

**Files:**
- Modify: `web/src/app/cmdb/(pages)/assetManage/autoDiscovery/featureLibrary/fingerprintTargets.ts`
- Modify: `web/.../featureLibrary/port/page.tsx`
- Modify: `web/.../featureLibrary/process/page.tsx`

- [x] 模型选择器列出已有 CMDB 模型
- [x] 自定义模型展示可编辑映射；内置模型映射只读
- [x] 原型 `web/public/prototypes/cmdb-custom-fingerprint.html` 的实例名改为模型级，不再按指纹各存一份
