# RUM 会话网络请求关联 APM 调用链

Status: implemented（2026-12-07）

来源：2026-11-27 发版说明写了「可从会话时间线跳转到关联的 APM 调用链」。核查后，这个能力对客户不成立。用户决定补成真实可用的能力，并给出约束：不改造、不 fork 开源社区的 OpenTelemetry 探针和 Faro 包。

## 问题

以下均为当前代码事实。

1. **CDN 路径没有浏览器追踪。** `packages/bklite-rum-sdk/src/cdn.ts` 的 `initCoreRum` 只装 `getWebInstrumentations()` 和可选回放。`propagateTraceHeaderCorsUrls` 声明了，但没有用到。业务请求不带 `traceparent`，后端探针各自生成新的 Trace ID。
2. **NPM、React 片段默认开着 Faro 追踪，但没人能用上它的结果。** `server/apps/rum/services/snippets.py` 的 `_init_lines` 固定写入 `new TracingInstrumentation()`（默认参数），带来三件事：
   - 同源请求都加 `traceparent`。会话没被抽中时，`@grafana/faro-web-tracing` 2.8.2 的采样器返回 `NOT_RECORD`，OpenTelemetry 仍注入 flag 为 `00` 的头。后端探针跟随父级采样，结果是：只要会话采样率小于 1，这部分请求在 APM 里就消失。
   - 生成的 `faro.tracing.fetch` / `faro.tracing.xml-http-request` 事件带 Trace ID（`rum.trace.id`）。但采集端 `classifyEvent` 把它们归为 `custom`，`sanitizeEventContext` 的默认分支清空全部字段，会话页不展示。
   - 浏览器 Span 经 `CoreRumTransport` 的 traces 通道写入 RUM VictoriaTraces。Server 只在健康检查时探测这个库，没有任何读取方。
3. **会话页只在错误行显示 Trace 链接。** `session_journey`（`server/apps/rum/services/victoria_analytics.py`）的网络行没有 `traceId`，`web/src/app/rum/sessions/[sessionId]/page.tsx` 的网络行也没有链接。
4. **Go 接入示例不会接续上游 Trace。** `server/apps/apm/services/integration_configuration.py` 的 `_GO_SDK_GUIDE` 只调用了 `otel.SetTracerProvider`。Go 的全局传播器默认什么也不做，也不读 `OTEL_PROPAGATORS`，所以 `otelhttp` 收不到浏览器传来的 `traceparent`。

## 已确认决策（2026-12-04 与用户讨论）

- **不改开源探针。** APM 语言探针、Faro、OpenTelemetry JS 都按原版使用；定制只通过它们的公开配置项完成，不复制、不打补丁。
- **默认关闭。** 接入页新增开关「关联 APM 调用链」，三种片段语义一致：开关关闭时，片段里没有任何浏览器追踪。CDN 脚本由平台托管，已上线页面会直接加载新版本，所以追踪不能进默认路径。
- **只给本会话被抽中的请求加头。** 会话被抽中时加 `traceparent`，flag 为 `01`；没被抽中时一律不加，后端按 APM 接入时选的比例自行采样。浏览器端不另设追踪采样率。代价是：被抽中会话发出的请求，后端会全部记录，接入时选的 APM 采样比例对这部分请求失效。接入页和文档要写明这一点。
- **加头范围。** 开关打开后，同源请求都加。跨域请求只给接入页列出的源加，客户需要在自己的接口上允许 `traceparent`、`tracestate` 请求头。
- **浏览器 Span 不上报。** 它们没有读取方，上报只会占 RUM 的追踪队列和存储。

## 设计

### 1. 数据形状

浏览器端在 fetch / XHR 的 Span 上写一个属性，值是字符串：

| 属性 | 值 | 谁写 |
| --- | --- | --- |
| `bklite.trace.propagated` | `"1"`：本次请求确实加了 `traceparent`；`"0"`：没加 | 自定义传播器在注入时写 `"1"`；`applyCustomAttributesOnSpan` 在 Span 结束前补 `"0"` |

这个属性同时是「新 SDK 产生的追踪事件」的标记。采集端只认带这个属性的追踪事件，旧 NPM 片段的追踪事件保持原样，不会和资源计时的网络行重复。

采集端写入 VictoriaLogs 的网络行，在现有字段上新增：

| 字段 | 来源 |
| --- | --- |
| `rum.event.type` = `network` | 事件名是 `faro.tracing.fetch` 或 `faro.tracing.xml-http-request`，且带 `bklite.trace.propagated` |
| `rum.network.url` | Span 的 URL 属性。以实际载荷为准，可能是 `http.url` 或 `url.full`；与资源计时的 `name` 使用同一种 URL 消毒 |
| `rum.network.status` | `http.status_code` / `http.response.status_code` |
| `rum.network.duration` | `duration_ns` 换算成毫秒，口径与资源计时相同 |
| `rum.network.initiator` | 由事件名得出：`fetch` 或 `xmlhttprequest`，与资源计时的取值一致 |
| `rum.network.trace_propagated` | `bklite.trace.propagated` 为 `"1"` 时为 `true` |
| `rum.trace.id` | 现有 `populateCommon` 已从事件的 trace 上下文写入，不改 |
| 记录时间 | 请求开始时间。Faro 用 Span 结束时间做事件时间，采集端要减去时长，和资源计时的口径保持一致 |

会话 API 的网络行新增 `traceId`。只有 `rum.network.trace_propagated` 为真时才填，否则为空串。没加头的请求，这个 ID 只存在于浏览器，链过去必然找不到。加过头但状态为 0 的请求仍给 `traceId`：跨域预检失败时链接会落空，但主动取消的请求后端往往已处理，按状态隐藏会误伤后者。

### 2. 浏览器 SDK（`packages/bklite-rum-sdk`）

- 新增追踪入口 `createCoreRumTracing({ propagateTraceHeaderCorsUrls?: string[] })`，返回一个配置好的 `TracingInstrumentation`（`@grafana/faro-web-tracing` 2.8.2，原样使用）。只通过它的公开选项定制：
  - `propagator`：只在 Span 的 `traceFlags` 带采样位时注入，并给 Span 写 `bklite.trace.propagated = "1"`。优先委托给上游的 `W3CTraceContextPropagator`；如果 NPM 下解析不到 `@opentelemetry/core`，可以写一个只做 inject 的最小实现，但必须有 W3C 格式测试。取 Span 上下文可以用 `faro.api.getOTEL()` 拿到的 `trace`，不必另外依赖 `@opentelemetry/api`。
  - `instrumentationOptions.propagateTraceHeaderCorsUrls`：把接入页填的源转成锚定的正则，例如 `https://api.example.com` 转成 `^https://api\.example\.com(?::443)?([/?#]|$)`，不让 `https://api.example.com.evil.test` 匹配上。OpenTelemetry 的字符串匹配是整串相等，所以必须转正则。
  - `fetchInstrumentationOptions` / `xhrInstrumentationOptions` 的 `applyCustomAttributesOnSpan`：属性还没写时补 `"0"`。
- 开启追踪时，Faro 配置 `trackResources: false`，fetch / XHR 的网络行改由追踪事件提供，事件条数不变。代价是追踪看不到的请求不再有网络行，比如 SDK 初始化前发出的请求和 `sendBeacon`。文档要写明。
- `CoreRumTransport` 不再发送 trace 条目，整段删除 traces 通道。删之前先 grep 确认 Server、Web、采集端都没有读取 RUM VictoriaTraces 的浏览器 Span，健康检查除外。采集端的 `traces/rum` 管道不动。
- NPM：追踪放在子路径 `bklite-rum-sdk/tracing`。不开追踪的客户不需要安装 `@grafana/faro-web-tracing`。
- CDN：
  - `initCoreRum` 新增 `tracing?: { propagateTraceHeaderCorsUrls?: string[] }`，删除现在未使用的顶层 `propagateTraceHeaderCorsUrls`。
  - 追踪单独打包成 `bklite-rum-tracing.js`，和回放一样，只在开启时由片段加载；配置了 tracing 但脚本没加载时静默跳过。
  - **硬约束：追踪脚本必须复用主包里的 Faro 实例。** `getDefaultOTELInstrumentations` 的 `requestHook` 直接调用模块级的 `faro.api.getActiveUserAction()`。如果追踪脚本再打一份 `@grafana/faro-web-sdk`，副本里的 `faro` 是空对象，fetch 钩子会抛错。可行做法之一：主包把 faro-web-sdk 的模块对象挂在私有全局上，追踪包构建时用 Bun 插件把 `@grafana/faro-web-sdk` 解析到读取这个全局的 shim。这属于构建配置，不改上游源码。
  - 体积：不开追踪的客户，主 CDN 脚本 gzip 后增量不超过 2 KB。追踪脚本的实测体积写进验收记录，并像 `bundle-size.test.ts` 一样设上限测试。
- 版本号升到 `0.2.0`。`BKLITE_RUM_SDK_VERSION`、`package.json`、前端 `SDK_PACKAGE_VERSION`、`web/public/rum/` 下的 tgz 一起改，`release-artifact.test.ts` 锁定。构建产物照旧入库。

### 3. 采集端（`deploy/rum/collector/.../farorumreceiver`）

- `classifyEvent`：事件名是 `faro.tracing.fetch` 或 `faro.tracing.xml-http-request`，并且 context 里有 `bklite.trace.propagated` 时，归为 `network`。没有这个属性时，仍归为 `custom` 并清空 context，与现在相同。
- `sanitizeEventContext`：给这两种事件加白名单，只放行第 1 节表里用到的源字段。URL 类字段用 `contextURL`。其余属性一律丢弃，包括 user agent、请求体大小、用户操作名等。
- `promoteNetworkAttributes`：按第 1 节表映射，记录时间改为请求开始时间。

### 4. Server

- `snippets.py`：
  - 输入新增 `tracing: { enabled: bool, propagateTraceHeaderCorsUrls: string[] }`。
  - 校验：每一项必须是绝对 http(s) 源，不带路径、查询串、片段和空白；最多 20 项；`enabled` 为假时忽略列表。
  - 开关关闭：NPM、React 片段删除 `TracingInstrumentation` 的导入和实例，安装命令和 overrides 里也去掉 `@grafana/faro-web-tracing`；CDN 片段与现在相同。
  - 开关打开：安装行和 overrides 加 `@grafana/faro-web-tracing@2.8.2`、`@opentelemetry/core@2.8.0`（`dist/tracing.js` 直接 import 后者）；NPM、React 片段从 `bklite-rum-sdk/tracing` 导入，加 `trackResources: false` 和 `createCoreRumTracing({...})`；CDN 片段多一行 `<script src=".../bklite-rum-tracing.js">`，`initCoreRum` 多一个 `tracing` 字段。片段生成规则仍须同时符合 JS 和严格 TS，参照 `rum-sdk-onboarding` 的验收记录。
- `victoria_client.parse_event` 读出 `rum.network.trace_propagated`；`session_journey` 的网络行按第 1 节规则填 `traceId`。
- `integration_configuration.py`：
  - `_GO_SDK_GUIDE` 的 main 说明里，在 `otel.SetTracerProvider` 旁边加上 `otel.SetTextMapPropagator(propagation.NewCompositeTextMapPropagator(propagation.TraceContext{}, propagation.Baggage{}))` 和对应 import。要确认 `go.opentelemetry.io/otel/propagation` 已在离线包锁定的模块里，不新增模块。
  - C++、Erlang、Swift 示例各加一句说明：要接续浏览器的调用链，需要在 HTTP 入口用该 SDK 的标准接口从请求头提取上下文。
  - 探针、环境变量和其他语言不改。

### 5. Web

- `web/src/app/rum/setup/[name]/page.tsx`：在「会话回放」旁加开关「关联 APM 调用链」，打开后出现跨域源列表。先看 `applications/ui/origin-editor.tsx` 能否复用。开关下方用一句话说明两件事：被抽中会话的请求会被后端全部记录；跨域接口要允许 `traceparent`、`tracestate`。
- 补充（2026-12-07）：这个开关只写入即将复制的片段，不代表应用已经在关联，刷新后回到关闭。接入页用最近 1 小时的网络请求单独显示线上状态：有 `rum.network.trace_propagated=true` 为「线上已关联」，有网络请求但没有为「线上未关联」，没有网络请求或查不到数据时分别说明。状态来自应用 status 接口的 `traceLink`，查询失败不影响其余自检字段。
- 会话详情网络行：`traceId` 非空时显示「调用链」链接，复用 `rumTraceHref`。错误行的现有链接不变。
- 类型、i18n 跟着补。只改文案、接口和参数，不动布局与主题，不必通读 DESIGN。

### 6. 文档

- `deploy/rum/APP-ONBOARDING.md`：写开启方法、跨域放行示例、采样影响、哪些请求不再有网络行、哪些 APM 接入方式能接上（零代码探针能接；Go 需要示例里的传播器；C++、Erlang、Swift 需手动提取；OBI eBPF 不承诺）。
- 不改历史发版说明。

## 不做

- 修改、fork 或给 Faro、OpenTelemetry JS、APM 语言探针打补丁。
- 浏览器端独立的追踪采样率，或在 Trace 头里携带 RUM 会话 ID。
- 浏览器 Span 写入 APM，或在 APM 调用链里展示浏览器 Span。
- 从 APM 调用链反跳到 RUM 会话。
- 页面加载（document 请求）的关联。这需要服务端回写 `Server-Timing: traceparent`，属于改造客户后端。
- 旧数据回填。错误行链接的行为不变。
- OBI eBPF 能否接续上游 `traceparent`：本次不验证，也不承诺。

## 实施顺序

每一步单独验证通过后再进入下一步。

0. **原型，决定能否继续**：CDN 追踪脚本复用主包 Faro 实例，在真实浏览器里发一次同源 fetch，确认请求头、`bklite.trace.propagated` 和事件形状（URL、状态码字段的实际属性名），并量出两个脚本的体积。如果达不到第 2 节的体积约束，或者必须改上游源码，停下来回报。
1. SDK：传播器、源匹配、标记、transport 删除 traces 通道、NPM 子路径、CDN 入口、版本号。
2. 采集端：分类、白名单、映射。
3. Server：片段、会话网络行、Go 示例和其他示例说明。
4. Web：接入页开关、网络行链接。
5. 文档。
6. 本机真实环境端到端验证（见验收）。

## 验收

### 自动化

- SDK `bun run check` 通过，且覆盖：
  - 会话被抽中时注入 `00-<32hex>-<16hex>-01`，没被抽中时不注入任何头。
  - 同源请求注入；列出的跨域源注入；没列出的源、`https://api.example.com.evil.test` 不注入。
  - Span 上的 `bklite.trace.propagated` 在注入时为 `"1"`，否则为 `"0"`。
  - transport 不发 trace 条目。
  - 主 CDN 脚本 gzip 增量不超过 2 KB，追踪脚本有体积上限测试。
- 采集端 `go test ./internal/rum/components/farorumreceiver/ -count=1` 通过，且覆盖：
  - 带标记的追踪事件变成 network，字段按表映射，URL 查询串按现有策略消毒，Trace ID 保留，时间为请求开始时间。
  - 不带标记的追踪事件仍是 custom，context 为空。
  - 资源计时事件不变。
- Server `apps/rum/tests` 和相关 `apps/apm/tests` 通过，且覆盖：
  - 开关关闭时，NPM、React 片段不含 `TracingInstrumentation` 和 `faro-web-tracing`。
  - 开关打开时，三种片段都含追踪配置。
  - 非法源、带路径的源、超过 20 项时报校验错误。
  - 网络行只在 `trace_propagated` 为真时返回 `traceId`。
  - Go 示例含 `SetTextMapPropagator`。
- Web：`pnpm lint`、`pnpm type-check`、`pnpm test:rum` 通过；网络行在 `traceId` 为空时不渲染链接。基线失败要单独列出原始输出。

### 本机真实环境（必须做；做不到的环节要明确说明卡在哪）

底座用 `make -C deploy/local dev-up`，应用侧用 `deploy/local` 的 Make 目标起 Server、NATS 监听、Celery 和 Web。RUM 网关与 APM 数据链路也要起来。后端用 `deploy/apm/demo/service.py`（已经从请求头提取上下文），或任意一个按 APM 接入页零代码探针接入的服务。

1. 测试页用 CDN 片段并打开开关，同源调用 demo 后端。浏览器网络面板看到 `traceparent` 以 `-01` 结尾；会话详情的网络行出现「调用链」；点击后，APM 调用链页按同一个 Trace ID 显示 demo 服务的入口 Span。
2. 会话采样率设为 0（或强制当前会话不被抽中）：后端收到的请求没有 `traceparent`。
3. 跨域：没列出的源，没有头，也没有预检；列出的源有头。后端没放行时，记录请求失败的现象；放行后请求成功，可以跳转到调用链。
4. 开关关闭的 CDN 片段：请求不带 `traceparent`，网络行仍来自资源计时，与改动前一致。
5. 旧 NPM 片段（默认 `TracingInstrumentation`，没有标记）：同一个请求只出现一条网络行。
6. NPM 片段打开开关，在干净的 Vite 工程里只按片段首行安装、粘贴片段，构建通过并能复现第 1 步。
7. APM 接入采样率设为 10% 的后端：被抽中会话发出的请求全部出现在 APM，与文档描述一致。

证据：会话页和 APM 调用链页截图、请求头截图或抓包、各命令输出。

## 待确认

无。

## 验收记录（2026-12-04）

第 0 步原型通过，没有改上游包。CDN 追踪脚本通过主包挂出的模块对象复用同一个 Faro 实例。原型实测：改前主包 raw 293373 / gzip 63422；挂上共享实例后 raw 293572 / gzip 63499（gzip +77，低于 2 KB）。追踪包原型 raw 408851 / gzip 73897。真实 Chrome 里同源和列出的源 `traceparent` 以 `-01` 结尾，事件属性名是 `http.url`、`http.status_code`（同时兼容 `url.full`、`http.response.status_code`）。最终交付用测试同款 `zlib.gzipSync` 再量：主包 raw 293527 / gzip 63431（测试基线 63463，增量 -32）；追踪包 raw 391654 / gzip 73265。

- SDK `bun run check`：91 passed，0 failed。覆盖抽中注入 `-01`、未抽中不注入、同源和列出源注入、`evil.test` 不注入、标记 `"1"`/`"0"`、transport 不发 trace、主包 gzip 不超过基线 +2048、追踪包体积上限。
- 采集端 `go test ./internal/rum/components/farorumreceiver/ -count=1`：73 passed，0 failed。带标记的追踪事件变成 network，URL 查询串消毒，时间为请求开始；不带标记的仍是 custom 且 context 为空；资源计时事件不变。
- Server：`INSTALL_APPS` 临时补上 `cmdb` 后 `uv run pytest apps/rum/tests apps/apm/tests/test_ingest_snippets.py --no-cov` 473 passed，0 failed，15.68s。不补 `cmdb` 时 Django 在 `monitor.ready` 导入 CMDB 模型处失败，与本改动无关，未改 `.env`。覆盖开关关闭不含 `TracingInstrumentation` / `faro-web-tracing`、开关打开三种片段都含追踪、非法源和超过 20 项校验失败、网络行只在传播时带 `traceId`、Go 示例含 `SetTextMapPropagator`、C++/Erlang/Swift 含提取上下文那一句。
- Web `pnpm test:rum`：141 passed，1 failed，另有 1 个文件不是套件而报失败。失败的 `four-state.test.ts`（`page.tsx missing loading`）和 `locales/missing-keys.test.mjs`（`No test suite found`，它只 `console.log`）都不是本次改过的文件。`pnpm exec eslint` 对改过的 rum 文件无输出。`pnpm exec tsc --noEmit` 失败，输出里 `error TS` 318 条，其中 rum 只有一条，且不在本次文件里：`src/app/rum/__tests__/api-queries.test.ts(175,33): error TS2339: Property 'version' does not exist`。空 `traceId` 不渲染链接由 `network-trace-link.test.tsx` 覆盖并通过。没有跑全仓 `pnpm lint`。
- 本机端到端。本机原先没有 RUM 网关进程；临时用现有 Redis、VictoriaLogs `127.0.0.1:9428` 和 RUM VictoriaTraces `127.0.0.1:10429` 在宿主机起了网关，验完已停。给 `bklite-web` 临时加过测试摘要和源，验完已删（keys 集合回到 1，临时源已不在）。demo storefront `127.0.0.1:18081` 把请求导出到 APM VictoriaTraces `127.0.0.1:10428`。
  1. CDN 开关打开、会话采样率 1、同源 `/api/same` 代理到 demo：`traceparent` 为 `00-6d6793b281edb69a07fc80a95245ec92-a4c268c64321f343-01`。会话 `UPsm6yCtL2` 的网络行有「调用链」，链到同一个 Trace ID。APM 页 Span 数 7，入口是 `demo-storefront` 的 `GET /api/products`。截图 `/tmp/rum-trace-e2e/session-network.png`、`/tmp/rum-trace-e2e/apm-trace.png`。请求头抓包 `/tmp/rum-trace-e2e/result.json`。
  2. 同一页 `samplingRate: 0`：后端收到的 `/api/same` 没有 `traceparent`（抓包里是 null）。
  3. 未列出的 `127.0.0.1:5912`：GET 到达且 `traceparent` 为 null，没有 OPTIONS。列出的 `127.0.0.1:5911` 未放行 `traceparent` 时，浏览器预检带 `Access-Control-Request-Headers: traceparent`，页面 `TypeError: Failed to fetch`。放行后请求 200，`traceparent` 以 `-01` 结尾。这条列出的源不是 APM 服务，VictoriaTraces 里没有它的 Trace；同源 demo 那条已经能从会话页点进 APM。
  4. CDN 不传 `tracing`：`/api/same` 没有 `traceparent`。VictoriaLogs 里该 URL 的网络行包含 `faro.performance.resource`，没有 `rum.network.trace_propagated`。
  5. 旧写法 `new TracingInstrumentation()`、不关 `trackResources`、没有标记：`/api/old-snippet` 只有一条 network 行，事件名 `faro.performance.resource`。同一会话里的 `faro.tracing.fetch` 类型是 custom，`attributes` 为空，没有变成第二条网络行。抓包 `/tmp/rum-trace-e2e/npm-old.json`。
  6. `/tmp/rum-trace-e2e/vite-app`：只按片段首行安装 tarball、`@grafana/faro-web-sdk@2.8.2`、`@grafana/faro-web-tracing@2.8.2`、`@opentelemetry/core@2.8.0`，另装了构建用的 vite 和 typescript。粘贴打开开关的 NPM 片段后 `tsc --noEmit && vite build` 通过（494 modules，`dist/assets/index-Bihm4z-l.js` 222.21 kB）。打开构建产物，同源 `/api/products` 的 `traceparent` 为 `00-38834d4bf06876dbeb3df223036ad4d8-0e9c819f94e3899e-01`。VictoriaLogs 只有一条 network 行（`faro.tracing.fetch`，`rum.network.trace_propagated=true`）。APM 有 7 个 Span，入口 `GET /api/products`。会话 id `2DTe8vW1im`。没有再为这个会话单独截控制台。
  7. 在 demo 镜像里另起进程，采样器 `ParentBased(root=TraceIdRatioBased(0.1))`，不改正在跑的 demo 容器。8 条 flag `01` 的父 Trace（`aa110000000000000000000000000001` 到 `…0008`）全部出现在 `demo-ratio-probe`，操作名 `GET /ratio-sampled`。flag `00` 的 `bb110000000000000000000000000009` 没有出现。

未改「已确认决策」和「不做」。源匹配正则相对规格示例把结尾从 `(/|$)` 放宽为 `([/?#]|$)`，查询和 hash 也能匹配，`evil.test` 仍不匹配。开关打开时安装行和 overrides 多了 `@opentelemetry/core@2.8.0`，因为发布的 `dist/tracing.js` 直接 import 它，否则第 6 步只装首行无法构建。

验收后修改：追踪耗时改为四舍五入的整数毫秒（`1500000` 纳秒为 `2`，`1499999` 纳秒为 `1`），请求开始时间仍按纳秒回推；Go 示例把两个 import 挪到 main 代码段前单独说明。`go test ./internal/rum/components/farorumreceiver/ -count=1` 73 passed、0 failed；`uv run pytest apps/rum/tests apps/apm/tests/test_ingest_snippets.py --no-cov`（`INSTALL_APPS` 临时加 `cmdb`）473 passed、0 failed。未重跑端到端。

## 补充验收（2026-12-07，按真实接入方式）

控制台新建应用 `trace-link-e2e`，允许源 `http://127.0.0.1:18090`。控制面把该应用写入 Redis（keys 集合 1 个、origin 在集、enabled=1），没有手写 Redis。接入页打开「关联 APM 调用链」，跨域源填 `http://127.0.0.1:18091`。从页面 DOM 复制的 CDN 片段在 `/tmp/rum-trace-e2e-real/cdn-snippet-from-dom.html`，截图 `/tmp/rum-trace-e2e-real/setup-tracing-on.png`。片段里的 `endpoint` 是 `http://localhost:3000/rum/v1`。

停在采集地址。`POST http://localhost:3000/rum/v1/collect` 返回 Next 的 404（正文在 `/tmp/rum-trace-e2e-real/collect-via-next.txt`）。同一台机器上 `http://localhost:3000/rum/bklite-rum-sdk.js` 和 `bklite-rum-tracing.js` 是 200，网关 `127.0.0.1:4319/rum/v1/collect` 在无合法头时返回 400。本机 Next 没有把 `/rum/v1/collect` 转到网关。没有改片段、没有改代码。因此没有起 nginx，没有在浏览器里点请求按钮，第 5、6 步未做。临时网关和 controller 已停。应用 `trace-link-e2e` 留在控制台。

续跑：本机用 nginx 容器 `rum-e2e-nginx` 按 `deploy/rum/OPS-DEPLOY.md` 的路由表模拟入口网关。`127.0.0.1:18080` 已被占用，入口改听 `127.0.0.1:18082`：`/rum/v1/collect` → 4319，`/rum/v1/replay` → 4320，其余 → Web 3000，并转发 `Host` 与 WebSocket。`POST http://127.0.0.1:18082/rum/v1/collect` 无合法头返回网关 400 `{"error":"Bad Request"}`，不是 Next 的 404。从该入口登录控制台成功。重新复制的片段里脚本和 `endpoint` 都是 `http://127.0.0.1:18082`（`/tmp/rum-trace-e2e-real/cdn-snippet-ingress.html`，截图 `setup-tracing-on-ingress.png`）。业务页 `127.0.0.1:18090` 的 `/api/` 由 nginx 反代 storefront `18081`，跨域 `127.0.0.1:18091` 反代 catalog 并放行 `traceparent`/`tracestate`。access log 在 `/tmp/rum-trace-e2e-real/page.log`、`cross.log`。

开关打开，会话 `6cREnfjz3E`，三条请求各一行，耗时为整数毫秒，且不小于 APM 入口 Span：

| 请求 | Trace ID | 浏览器 | APM 入口 |
| --- | --- | --- | --- |
| 同源 fetch | `ddef534f017352a563cb6ed33234d559` | 61ms，initiator `fetch` | `demo-storefront` `GET /api/products` 51ms |
| 同源 XHR | `23a7fbf06dcfeae43dcabc7b151a5090` | 84ms，initiator `xmlhttprequest` | `demo-storefront` `GET /api/products` 76ms |
| 跨域 fetch | `6a66977b700cf4b92e18b33177c861e6` | 46ms，initiator `fetch` | `demo-catalog` `GET /products` 41ms |

nginx 里三次 `traceparent` 都以 `-01` 结尾。三行都有「调用链」，从入口地址点开的 APM 页 Trace ID 与上表一致。截图：`session-network.png`、`apm-fetch.png`、`apm-xhr.png`、`apm-cors.png`。

开关关闭后换上新复制的片段（`cdn-snippet-off.html`），新会话 `mTuNfuU4Z2`。两次同源请求的 nginx `traceparent` 为 `-`。网络行来自 `faro.performance.resource`（fetch 62ms、XHR 84ms），没有 `rum.trace.id`，页面上没有「调用链」。截图 `session-off.png`。临时 nginx、网关和 controller 已停。没有改产品代码。
