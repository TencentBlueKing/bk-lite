# 会话网络行展示 Trace ID

Status: implemented（2026-12-07）

来源：2026-12-07 验收截图。会话 `6cREnfjz3E` 的网络行只有灰色「调用链」，调用链页标题是 Trace ID。两张图没有共同的可见标识。浏览器耗时 46ms、入口 Span 41 毫秒，用户无法确认是同一条请求。

## 问题

当前代码事实：

1. 网络行链接不带 Trace ID。`web/src/app/rum/sessions/ui/network-trace-link.tsx` 的文案是 `rum.sessions.traceLink`（中文「调用链」，英文「Trace」），样式与旁边的地址、耗时相同。
2. 错误行已经带完整 ID。`web/src/app/rum/sessions/[sessionId]/page.tsx` 活动时间线里，错误行链接文案是 `Trace: ` 加 `presentedError.traceId`，地址来自 `rumTraceHref`。
3. 调用链页标题已经是完整 Trace ID（`web/src/app/rum` 之外的 `web/src/app/apm/explore/traces/[traceId]/page.tsx`）。网络事件只出现在「网络」页签，活动页签过滤掉了 `network`。

## 已确认决策（2026-12-07）

- 网络行链接文案与错误行一致：`Trace: ` 加去掉首尾空白后的 Trace ID。ID 不截断，方便和调用链页标题逐字对照。
- 沿用错误行的英文前缀 `Trace:`，中文界面也一样。Trace ID 是对照用的标识，不翻译。
- 空 ID、纯空白、非字符串仍然不渲染链接。`rumTraceHref` 的地址规则不变。
- 不改调用链页，不在调用链页显示会话号或浏览器地址，不在网络行显示 fetch / XHR。

## 设计

只改 `NetworkTraceLink`：

- 链接文字为 `Trace: ${id}`，`id` 是 `rumTraceHref` 用来生成地址的那个去空白后的值。地址仍是 `/apm/explore/traces/${encodeURIComponent(id)}`。
- 样式与错误行链接相同：`font-mono text-xs text-[var(--color-text-3)] hover:text-[var(--color-primary)] hover:underline`。加上 `break-all`，32 位 ID 换行时不被截断。
- `rum.sessions.traceLink` 不再使用，从 `web/src/app/rum/locales/zh.json` 和 `en.json` 删除。
- 错误行、调用链页、接口和采集端不动。

## 不做

- 调用链页回跳会话，或在调用链页展示 RUM 属性。
- 网络行展示请求类型、采样标记或其他字段。
- 截断 Trace ID、单独的复制按钮、耗时口径说明。
- 活动页签里给网络事件加链接。网络事件不在该页签。

## 验收

- `web` 下 `pnpm exec vitest run src/app/rum/__tests__/network-trace-link.test.tsx` 通过，并覆盖：
  - 空串、空白、`null` 不渲染链接。
  - `00112233445566778899aabbccddeeff` 的链接文字是 `Trace: 00112233445566778899aabbccddeeff`，地址是 `/apm/explore/traces/00112233445566778899aabbccddeeff`。
  - 首尾有空白的 ID，链接文字和地址都用去掉空白后的值。
- 改过的文件 `pnpm exec eslint` 无报错。`pnpm exec tsc --noEmit` 里 `src/app/rum` 不出现新的类型错误。已知基线 `src/app/rum/__tests__/api-queries.test.ts` 的 `version` 报错与本次无关，保留原始输出。
- 浏览器：打开一次带 Trace ID 的会话「网络」页签。每条有关联的行都能看到完整 `Trace: <id>`。点其中一行，调用链页标题的 ID 与链接文字里的 ID 相同。没有 Trace ID 的行不出现该链接。控制台或数据不可用时停下来说明，不要改数据来凑页面。

## 验收记录

2026-12-07，未提交。

- `cd web && pnpm exec vitest run src/app/rum/__tests__/network-trace-link.test.tsx`：3 项通过（空串 / 空白 / `null` 不渲染链接；完整 ID 的文字与地址；首尾空白去掉后再写入文字和地址）。
- `cd web && pnpm exec eslint src/app/rum/sessions/ui/network-trace-link.tsx src/app/rum/__tests__/network-trace-link.test.tsx`：退出码 0，无报错。两个 locale JSON 不在 eslint 配置范围内，已用 `json.load` 确认可解析。
- `cd web && pnpm exec tsc --noEmit --pretty false`：退出码 1，全仓 318 条既有 `error TS`。`src/app/rum` 只有这一条基线，与本次无关：
  `src/app/rum/__tests__/api-queries.test.ts(175,33): error TS2339: Property 'version' does not exist on type '{ release: string; errorCount: number; distinctIssues: number; affectedSessions: number; affectedUsers: number; firstSeen: string; lastSeen: string; lcpP75: number; inpP75: number; newIssues: number; ... 7 more ...; isBaseline?: boolean; }'.`
- 浏览器：本机 `next dev` 在 `http://127.0.0.1:3000`。打开 `http://127.0.0.1:3000/rum/sessions/6cREnfjz3E?application=trace-link-e2e&range=24h`，网络页签 3 行都有完整 Trace ID：
  - `Trace: ddef534f017352a563cb6ed33234d559`（61ms）
  - `Trace: 23a7fbf06dcfeae43dcabc7b151a5090`（84ms）
  - `Trace: 6a66977b700cf4b92e18b33177c861e6`（46ms）
  点 46ms 那一行，调用链页地址是 `/apm/explore/traces/6a66977b700cf4b92e18b33177c861e6`，面包屑标题是同一个 `6a66977b700cf4b92e18b33177c861e6`，入口 Span `GET /products` 41 毫秒。这个会话没有缺少 Trace ID 的网络行，空 ID 不渲染只由单测覆盖。
- 截图：`/tmp/rum-network-trace-id/session-network.png`、`/tmp/rum-network-trace-id/trace-page.png`。
