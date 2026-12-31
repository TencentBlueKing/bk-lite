# 安全红线

> BK-Lite 安全基线与威胁约定。产品原则见 [PRODUCT.md](../../PRODUCT.md)；本文是可执行的红线与检查清单。

## 1. 密钥与配置(强制红线)

- 仅以 `*.example` / `*.template` 提供样例,**真实密钥永不入库**。
- `.env`、`*.keystore`、`keystore.properties` 为敏感文件,已在 `.gitignore` / `mobile/.gitignore` 排除,不得绕过。
- 所有凭据(DB / NATS / JWT / Redis / NPM_TOKEN / MinIO)经**部署环境注入**,不写入代码、不写入日志。
- 国密私钥只经环境变量 `GM_SM2_PRIVATE_KEY` 注入，不写入 `SystemSettings`，不写入日志。浏览器业务 JSON 的覆盖范围见 [国密传输](gm-transport.md)。开关打开时，不得拒绝没有 `X-Gm-Transport: 1` 的 `/api/v1/` 明文。
- 新增 env 走 `os.getenv` 默认值,**不改 `server/envs/.env.example`**(该文件易冲突,见团队约定)。

## 2. 认证与会话

- 自定义用户模型 `base.User`,多后端(Session / API Secret / 标准)。
- Web → 后端经 `/api/proxy/core/api/login/`，统一由现行认证辅助函数设置 `bklite_token` cookie；具体函数名以当前代码为准。
- Legacy 外部站点登录（bklite.ai / bklite.cn playground）：回跳 URL **不得**携带 JWT。服务端按 `LEGACY_THIRD_LOGIN_ALLOWED_CALLBACK_HOSTS`（默认空=禁用）校验回调 host 后签发一次性 `bk_lite_code`，外站再 POST `/api/proxy/core/api/legacy_third_login/exchange/` 兑 token。authorize/exchange 属登录链路，**不走** OpenAPI 网关。
- `bk_lite_login` 是内部函数,**不暴露为 URL 路由**。
- 认证源 / SSO 经 NATS 接入，接口规范见 [SSO NATS 接入规格](../operations/sso-nats-integration.md)。

## 3. 编码红线

- 禁止空 `except` 块(吞异常 = 吞安全事件)。
- 禁止在日志记录密码、token、cookie、个人敏感信息。
- TypeScript 禁用 `any`,用 `unknown` 收敛不可信输入,降低注入面。
- CMDB 图查询用 FalkorDB 语法,**禁止 Neo4j 语法**(误用语法可能导致注入/越权查询)。
- 权限校验不可被参数旁路 —— 历史上 `node_list` 出现过 `skip_permission` 旁路缺陷(见 `memory/project_issue_3125_fix.md`),涉及列表/详情接口须确认权限链未被跳过。

## 4. 外部输入与出站连接

- **用户可配置的出站目标必须经过统一策略。** REST、数据库、Webhook 等目标在 DNS 解析、重定向和实际连接阶段均须校验。允许范围与存量默认行为必须在相应工程规则中明确，不得由各调用点自行硬编码或隐式放行。Stargazer 配置采集与 IP 预检不对采集目标做 CIDR/域名白名单拦截。这与 Server Webhook/SSRF 内网白名单不是同一套策略。
- **运营分析 REST/Excel 转换只读这一批行**:转换在 Server 请求进程或既有 Excel Celery Worker 内，对当次已取到的行建临时 SQLite 表 `rows`，只执行一条 `SELECT`/`WITH`，然后删除临时库。查询不能拿到业务库凭据或 REST Header，不能 ATTACH、加载扩展或读写服务器文件。不另起 Runner，不增加端口、密钥或磁盘卷。已启用且没有可用查询的旧 Python 必须失败，不能执行脚本，也不能退回未转换宽表。证据：`server/apps/operation_analysis/services/transform/row_query.py`。
- **可膨胀输入必须在分配前设置多维上界**:图片、压缩包和归档文件同时限制编码大小、条目数、解码后尺寸/像素及预计内存,不得只限制请求体或压缩大小。
- **初始凭据必须有受控交付和恢复路径**:随机凭据须支持安全交付、首次轮换和恢复;生成、存储或解密失败时不得回退到固定弱密码、明文或可预测默认值。

### Webhook 出站例外

对[统一校验器](../../server/apps/core/utils/ssrf_validator.py)处理的 Webhook，云元数据等硬拒绝目标不能由许可名单覆盖。直接填写 IP 即便是公网地址也要有 CIDR 授权。域名走解析结果判定，公网默认允许，普通受限网段须有相应例外。精确域名和按规则允许的子域通配都不授权硬拒绝目标，子域通配也不包含根域本身。

这项取舍允许公有云通知域名正常使用，同时把内网地址例外交给部署方管理。不能把原有纯 IP 配置自动补入许可名单，或将该策略直接套到另有边界的模型端点、回调和采集目标。[适用范围](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/outbound-ssrf-whitelist-semantics/spec.md#L30-L38) [域名规则](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/outbound-ssrf-whitelist-semantics/spec.md#L75-L80)

## 5. 提交前安全自检

- [ ] 没有新增明文密钥 / token / 内网地址
- [ ] 没有新增空 `except`
- [ ] 日志无敏感字段
- [ ] 新权限接口的权限链已覆盖(无 skip 旁路)
- [ ] 改动若触及上传/反序列化/外部命令,已确认输入来源可信
- [ ] 可配置出站目标在解析、重定向和连接阶段均受策略约束
- [ ] 可膨胀输入已限制解码后资源,初始凭据无弱默认值回退

## 6. 自动化安全审计

仓库已落地安全审计循环(见 `memory/project_security_audit_loop.md` 与根目录 `security_audit_loop.md`):私密优先、全栈目标、产出完整 Patch,并用 `fp-check` 反假阳。发现高置信漏洞 → 走该流程,不在普通 PR 里夹带。

## 7. 上报路径

- 代码层疑似漏洞:走安全审计循环 + `fp-check` 验证后立项修复。
- 配置/部署层:经部署环境处置,不在仓库内 hotfix 密钥。
