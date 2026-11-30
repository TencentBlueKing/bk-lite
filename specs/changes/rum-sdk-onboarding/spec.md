# RUM 接入：SDK 能装上，路由能看懂

Status: implemented（2026-11-30，未提交）

来源：2026-11-30 用户反馈。客户按接入页「NPM（推荐）」接入，安装时找不到 `bklite-rum-sdk`。他们从 GitHub 找到源码，让 CodeBuddy 自行构建后数据能上报；但「视图与性能 → 按路由」里有一批路由显示成 `label:f571b6e681fe05a5`。

## 问题

以下均为当前代码事实。

1. **推荐接入装不上。** 接入页默认页签是 NPM（`web/src/app/rum/applications/ui/snippet-tabs.tsx`，`useState<TabKey>('npm')`；文案 `rum.detail.tabNpm` 为「NPM（推荐）」）。片段 `import … from 'bklite-rum-sdk'`，安装命令 `bun add --exact bklite-rum-sdk@0.1.0` 只在「高级」折叠里（`server/apps/rum/services/snippets.py` 的 `_version_pin_lines`）。该包只在仓库 `packages/bklite-rum-sdk`，从未发布；`npm view bklite-rum-sdk` 返回 404。
2. **推荐片段不写视图名。** `setView` 只在「高级」的路由补丁里（`_view_patch_lines`）。Faro 2.8.2 不会自动把视图名设成 URL，业务代码若把页面标题设成视图名，就不是路径。
3. **网关把非路径视图名换成指纹。** `deploy/rum/collector/internal/rum/components/farorumreceiver/translate.go` 的 `sanitizeRoute`：不含 `/` 且不匹配 `^[A-Za-z0-9._:/-]{1,128}$` 的值经 `safeTechnicalLabel` 变成 `label:` + 16 位十六进制，原文不落库。同一条事件的 `rum.page.url` 已有消毒后的页面地址，但不参与路由。
4. **路由列原样显示指纹。** `web/src/app/rum/views/lib/route-label.ts` 的 `rumRouteLabel` 只处理空值和「其他」。错误列表对 `message:` 已改为「消息已隐私化」，路由没有同等处理。
5. **独立收数域名下 CDN 脚本不可达。** `web/src/app/rum/lib/public-endpoints.ts` 用 `RUM_PUBLIC_ORIGIN` 拼 `sdkCdnUrl`；`deploy/rum/OPS-DEPLOY.md` §7 只要求该域名转发 `/rum/v1/collect`、`/rum/v1/replay`，脚本由 Web 返回，不在该域名上。

## 已确认决策

- NPM 通路由 BK-Lite 自带安装包提供：平台随版本发布 `bklite-rum-sdk-<version>.tgz`，片段用该地址安装。不发布到 npmjs。（2026-11-30 用户选择）
- 采集端隐私规则不放宽：页面标题等自由文本仍不落库，已入库的 `label:` 无法还原。
- 接入页默认页签为 CDN，标「推荐」；NPM、React 页签保留但不标推荐。（2026-11-30 用户选择）

## 设计

### 1. 安装包产物

- `packages/bklite-rum-sdk/scripts/build.ts` 在复制 CDN 文件后执行 `bun pm pack`，把 `bklite-rum-sdk-<version>.tgz` 写入 `web/public/rum/`，与 `bklite-rum-sdk.js` 一样作为入库产物随 Web 发布。文件名带版本，升级时旧文件删除。
- 包内容沿用 `scripts/check-pack.ts` 的清单；`@grafana/faro-web-sdk` 仍是 peer 依赖，由客户从自己的 npm 源安装。
- `packages/bklite-rum-sdk/package.json` 的 `version` 必须等于 `server/apps/rum/constants.py` 的 `BKLITE_RUM_SDK_VERSION`，且 `web/public/rum/` 下存在对应 tgz。用测试锁定，版本对不上即失败。
- `.github/workflows/rum-sdk-check.yml` 在上述文件变动时跑 `bun run check`，再要求 `web/public/rum` 与构建结果一致（构建逐字节可复现），防止只改源码不提交产物。
- 包内 README 与 `deploy/rum/APP-ONBOARDING.md` 写 tgz 安装方式；控制台用自签证书时用 `NODE_EXTRA_CA_CERTS` 指定 CA。

### 2. 接入片段

数据形状：片段输入新增 `sdkPackageUrl`，与现有 `sdkCdnUrl` 并列，由 `rumBrowserEndpoints` 产出。

| 字段 | 谁访问 | 用哪个地址 |
| --- | --- | --- |
| `collectUrl`、`replayUrl` | 终端用户浏览器 | `RUM_PUBLIC_ORIGIN`，缺省为控制台地址 |
| `sdkCdnUrl` | 终端用户浏览器 | 同上 |
| `sdkPackageUrl` | 客户开发者构建时 | 控制台地址 + `/rum/bklite-rum-sdk-<version>.tgz` |

- NPM、React 主片段第一行是安装命令注释：`// npm install <sdkPackageUrl> @grafana/faro-web-sdk@2.8.2 @grafana/faro-web-tracing@2.8.2`（React、Replay 按现有规则追加包）。不再出现 `bklite-rum-sdk@0.1.0` 这种依赖公开源的写法。
- 主片段默认带路由同步：现在 `_view_patch_lines` 的内容并入主片段，规则与 CDN `initCoreRum` 的 `syncViewFromLocation` 相同（加载、`pushState`、`replaceState`、`popstate` 时 `setView({ name: location.pathname || '/' })`）。
- 「高级」折叠只保留 `overrides` 版本锁定，以及把 `logicalViewNameForPathname` 改成路由模板的说明。文案 `rum.detail.advancedSnippet` 改为「高级，版本锁定与自定义路由名」。

### 3. 网关视图名回落

`translate.go` 的 `populateCommon` 与 `promoteViewAttributes`：

- `sanitizeRoute(meta.View.Name)` 结果为空或以 `label:` 开头时，改用 `meta.Page.URL` 的路径，经 `sanitizeRoutePath` 消毒（查询串、片段去掉，动态段收成 `:id`）。
- 页面地址也没有时，`rum.view.name` 不写入，不再写 `label:`。
- `view_changed` 的 `toView` 同规则，`rum.context.route` 与 `rum.view.name` 一致。
- `rumroutecap` 读的是 `rum.view.name`，聚合指标随之得到路径，不另改。

### 4. 历史 `label:` 数据

不处理（2026-11-30 用户决定：RUM 用户很少，不做旧数据兼容）。控制台不改，已落库的 `label:` 行按原样显示，过保留期后淡出；聚合指标库里的同类路由窗口最长 7 天。

### 5. 默认页签与部署文档

- `snippet-tabs.tsx` 默认页签改为 `cdn`，页签顺序 CDN 在前；`rum.detail.tabNpm` 去掉「（推荐）」，CDN 页签文案加「（推荐）」。
- `deploy/rum/OPS-DEPLOY.md` §7：设置 `RUM_PUBLIC_ORIGIN` 时，该域名除两条收数转发外，还要把 `/rum/bklite-rum-sdk.js`、`/rum/bklite-rum-replay.js` 转给 Web。tgz 只从控制台地址下载，不要求公网暴露。

## 不做

- 发布到 npmjs 或私有 registry。
- 保存页面标题，或把旧 `label:` 翻译回原文。
- hash 路由（`#/path`）的视图名。
- 片段生成后的远程巡检或自动升级。

## 验收

- 在一个干净的 Vite 工程里，只执行主片段首行的安装命令并粘贴主片段，构建通过；浏览后路由明细出现 `/system/dept` 这类路径。
- 业务代码把视图名设成「部门管理」，新事件在路由明细里显示该页的路径，不出现 `label:`。
- 视图名与页面地址都缺失的事件不写 `rum.view.name`。读侧沿用现有空路由归组（LogsQL 为空键，显示「—」；聚合指标为 `unknown`），不为此新增过滤：Faro 每条事件都带页面地址，这类事件只在异常上报时出现，过滤会让浏览数对不上。
- `RUM_PUBLIC_ORIGIN` 指向独立域名时，CDN 片段里的脚本地址在该域名可访问。
- `BKLITE_RUM_SDK_VERSION`、`package.json` 版本、前端 `SDK_PACKAGE_VERSION`、`web/public/rum/` 的 tgz 任一不一致时测试失败（`packages/bklite-rum-sdk/src/release-artifact.test.ts`）。
- 回归：`farorumreceiver` 现有路径消毒测试（`/customers/:id`、`/orders/:id/items/:id`）不变；`checkout` 这类合法 ASCII 视图名不回落。

## 待确认

无。

## 验收记录（2026-11-30）

- SDK `bun run check`：82 个测试通过，tgz 14 个文件、60.1KB（README 改后重打）；连续两次构建 tgz 与两个 CDN 脚本 shasum 不变。版本一致性测试改前端版本为 `0.1.1` 时变红，改回后变绿。
- 网关 `go test ./internal/rum/components/farorumreceiver/ ./internal/rum/components/rumroutecap/ -count=1` 通过。
- Server `apps/rum/tests` 282 passed（本机 `.env` 需在 `INSTALL_APPS` 补 `cmdb` 才能启动 Django，与本变更无关）。
- Web `pnpm test:rum` 139/140；失败的 `four-state.test.ts`（`rum/page.tsx` 缺 loading）与 `missing-keys.test.mjs`（非 vitest 套件）均为未改动文件的基线问题。eslint、`pnpm type-check` 通过。
- 干净 Vite 工程：主片段首行 `npm install http://127.0.0.1:3000/rum/bklite-rum-sdk-0.1.0.tgz …` + 主片段，`tsc && vite build` 通过。独立审查发现带类型的路由补丁让 NPM/通用框架主片段在 JS 工程里报语法错误，已改为不带类型注解、靠上下文推断的写法：生成的片段（含 Replay）`node --check` 通过，在装了平台 tgz 的干净工程里 `tsc --strict` 与 ES5 目标均通过。CDN 页签没有高级内容时不再渲染空的「高级」折叠（`web/src/app/rum/__tests__/snippet-tabs.test.tsx`）。
- 本机网关 + VictoriaLogs：视图名 `/pricing` → `/pricing`；「部门管理」+ `…/system/dept?x=1` → `/system/dept`，原文与查询串不落库；两者缺失 → 无 `rum.view.name`。
- 控制台「视图与性能 → 按路由」（本机 Server 接临时 VictoriaLogs；网关产出的三条记录改应用名为本机已登记的 `bklite-web` 写入）：`/pricing`、`/system/dept`、「—」（视图名与页面地址都缺失）。旧格式 `label:` 行的「未识别路由」显示层已按第 4 节撤掉。
- 未验：独立收数域名下 CDN 脚本转发。
- 附带：重建 `web/public/rum/bklite-rum-sdk.js` 同步了源码已有、旧产物缺失的会话采样率读取（`sessionTrackingRate`）。
