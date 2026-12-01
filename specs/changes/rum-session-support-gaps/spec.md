# RUM 会话支持待优化

Status: implemented（2026-12-01，未提交。本地 Web 已接入。抽中会话能播放，未打点按钮已记成点击）

2026-11-24 补充批次任务。任务都要做，按批次顺序做，后一批不替代前一批。本轮不改产品代码。已入库的哈希不能还原成账号，被收成 `message:` 的错误原文不能还原，没记过的 IP 也不会补出来。验收只看该批上线后的新事件。

2026-12-01 确认第 4 批停在抽中必达：默认抽样保持 10%，被抽中的会话必须能落、能播。不增加按工单指定某次会话必录。没抽中时，用第 3 批的点击名称区分操作失误。

2026-12-01 验收：第 1 到第 3 批以代码和单测通过。第 4 批用当前源码网关、抽样 0.1 打入会话 `3d470244b4a0a0f378a7fc91ca98a865`，产品清单状态为 `ready`，对象在 `rum-replay`。分布列文案键 `rum.views.dist.label` 改为「LCP 分布」。证明用的 Redis 和 MinIO 随后已拆除。

2026-12-01 本地 Web 接入：应用 `localweb`，浏览器打开 `http://127.0.0.1:3000`。会话列表用户是 `admin`，落地页是路径，环境与浏览器分列，回放列是「未录制」。错误列表能看到原文和页面，隐私化消息显示「消息已隐私化」。视图页头是窗口 P75 加样本数，分布列标题是「LCP 分布」。详情里客户端 IP 是 `127.0.0.1`。本机 VictoriaLogs 1.49 的 `row_min(字段, _time)` 只返回时间，落地页曾显示成 `{"_time":...}`；查询已改为 `row_min(_time)` 再从最早一条视图事件取路径。这次浏览器的回放请求没有 HTTP 状态，也没有进入回放索引。

2026-12-01 补验：命名点击只调用 `startUserAction`。Faro 要等 `end()` 才发出 `faro.user.action`，自带 instrumentation 已关闭，所以没有人收尾，名称不会入库，之后的事件还会进缓冲区。现在点到按钮或链接后立刻 `end()`。点「导出」后，VictoriaLogs 里有 `rum.event.type:action`、`rum.action.name` 为「导出」。回放打到采集端口 `:4319/rum/v1/replay` 时，该端口没有这条路由，响应是不带 CORS 的 404，浏览器状态为 0，录制被隔离。本地按 Edge 把 `/rum/v1/replay` 转到 `:4320` 后，会话 `cb61fc62614c1f96e7a59d966255254c` 的回放页状态是「可播放」，进度从 0:00 走到 0:05。产品默认抽样仍是 0.1。

来源：2026-11-24 用户反馈。用户拿着会话列表说看不出访问了哪个页面、访问 IP 和账号，无法判断报慢是真慢还是感觉慢、报错是真报错还是操作失误。同日把本地控制台 `bklite-web` 接到本地 RUM，用账号 `admin` 走了一遍，再对照 VictoriaLogs 与会话列表核对。

本地窗口内 `bklite-web` 共 1586 条事件。下面凡是「实测」都来自这次数据或当时打开的会话列表；「代码」指当前实现，不依赖这次采样。

## 用户要完成的事

支持拿到「某个账号在某段时间说慢或报错」之后，能定位到那次会话，并看出：

1. 打开过哪些页面，第一页是哪一页。
2. 页面和接口是不是真的慢，报错原文是什么。
3. 用户点了什么，或能播放这次会话的回放，用来区分操作失误。
4. 账号对得上。没有账号时，可以用 IP 把范围缩小。

## 这次已经够用

这些不要当成缺口重做。

- 页面耗时。会话详情时间线上的 TTFB、LCP 能说明这次访问真的慢。采集器那条会话的 TTFB、LCP 都是「较差」。
- 报错原文。唯一一条错误是 `Failed to fetch`，页面在 `/node-manager/cloudregion/node`，原文留在时间线上。列表「错误」列的红色 `1` 与这条对得上。
- 时长、开始时间。时长是第一条事件到最后一条事件的间隔。
- 走 `initCoreRum` 的接入会自动把路径写成视图名。本地列表因此能看到 `/ops-console/home`、`/rum/sessions` 等路径，不是用户截图里的「未知落地页」。
- 接口数据已经进了 VictoriaLogs。`network` 620 条，带地址、状态码、耗时；有超过 20 秒的请求，也有状态码 500。缺的是会话详情没有把它们展示出来。

## 定位

改界面时先打开下表的页面和列，不要从 `RumDualWorkbench` 下手。它只是会话页、路由页共用的外壳，列定义在各自的 `page.tsx`。

样式类只覆盖「格子怎么画」。账号变成哈希、落地页不是第一页、页头不是全站 P75、网络页签是 0，改 `className` 不会好，要改同一行里的数据字段。

| 条目 | 页面 | 列 / 控件 | 看见的样式 | 数据字段 |
| --- | --- | --- | --- | --- |
| 1 用户 | `/rum/sessions`，`web/src/app/rum/sessions/page.tsx` 的 `columns`，`key: 'user'`。同一值还出现在会话详情 `web/src/app/rum/sessions/[sessionId]/page.tsx` 的 `SessionMetaRow`（标签 `rum.sessions.user`），以及 `/rum/errors/detail` 的 `occurrenceColumns`，`key: 'userId'` | 列标题 `rum.sessions.user`。筛选在会话列表 `RumFilterBlock`，文案 `rum.sessions.userId`。合规删除输入在 `/rum/compliance`，`Form.Item` 标签 `rum.compliance.endUserId`，占位 `rum.compliance.endUserPlaceholder` | 列表宽 120，`truncateMiddle(s.userId, 18)`。空值文案「匿名」。详情空值文案是「匿名访客」 | 格子读 `s.userId`。筛选原样匹配 `rum.user.id`。哈希在 `deploy/rum/collector/internal/rum/components/farorumreceiver/translate.go` 的 `pseudonymousUserID`；`@` 被 `safeStableID` 丢掉。接入片段不调用 `setUser`：`server/apps/rum/services/snippets.py`。控制台自己的上报在 `web/src/components/rum-bootstrap.tsx`。删除请求把填入的原文交给控制面再哈希，填列表上的哈希对不上 |
| 2 落地页 | 会话列表 `key: 'landing'`。应用总览近期会话在 `web/src/app/rum/applications/[name]/overview/page.tsx` 的 `RecentSessions`，`key: 'entryRoute'`，标题 `rum.sessions.landing` | 列表第一行 `Link`，类 `truncate`。第二行 `span`，类 `truncate text-xs tabular-nums text-[var(--color-text-3)]`，内容是 `truncateMiddle(s.sessionId, 18)`。列 `ellipsis: true`。总览格子是 `span`，类 `truncate font-mono text-xs`，空值「—」 | 空路径用 `rum.sessions.landingPageUnknown`（未知落地页） | 两处都读 `entryRoute`，来自 `values(rum.view.name)` 的任意一项：`server/apps/rum/services/logsql_stats.py` 的 `_SESSION_STATS` 和 `sample_text`。路径同步只在 `snippets.py` 的 `_view_patch_lines`（进阶片段）和 `packages/bklite-rum-sdk/src/cdn.ts` 的 `syncViewFromLocation` |
| 3 环境 | 同上，`key: 'environment'` | 列标题 `rum.sessions.environment`。格子是 `DesktopOutlined` / `MobileOutlined` / `TabletOutlined` 加 `parseBrowser(s.userAgent)`。空 User-Agent 时 `parseBrowser` 返回「—」 | 宽 120。没有用到 `s.environment` | `web/src/app/rum/lib/format.ts` 的 `parseBrowser`、`parseDevice`。会话结束记录不写 User-Agent：`deploy/rum/collector/internal/rum/maintainer/session_end.go` 的 `sessionEndRecord` |
| 4 操作列 | 同上，`key: 'actions'` | `fixed: 'right'`，宽 80。有回放时是 `RumIconAction`，否则是 `span`，类 `text-[var(--color-text-4)]`，文字「—」 | 列标题 `rum.common.actions`，容易看成点击次数 | `s.hasReplay`。详情里的回放卡在 `web/src/app/rum/sessions/[sessionId]/page.tsx`，文案 `rum.sessions.replayNotAvailable`（未录制）。默认抽样 `server/apps/rum/constants.py` 的 `DEFAULT_REPLAY_SAMPLING_RATE` |
| 5 点击 | `/rum/sessions/:sessionId`，同上详情页 `RumMetricGrid` | 指标标题 `rum.sessions.actions`，值是 `journey.actions.length` | 时间线活动页签只收 `kind === 'action'` | 浏览器只认被点元素自己的 `data-faro-user-action-name`：`web/public/rum/bklite-rum-sdk.js` 的 `getUserActionNameFromElement`。`web/src` 没有这个属性 |
| 6 网络 / 控制台 | 同上详情页，时间线 `Segmented` 的 `value: 'network'`、`value: 'console'` | 页签计数 `counts.network`、`counts.console`。网络行用 `item.raw.status`、`item.raw.url` | 计数来自时间线项，不来自样式 | 前端 `buildTimeline` 只遍历 `data.network`、`data.console`。`server/apps/rum/services/victoria_analytics.py` 的 `session_journey` 不往这两个数组里追加。库里的字段是 `rum.network.url`、`rum.network.status`、`rum.network.duration` |
| 7 IP | 会话列表没有 IP 列。详情侧栏 `SessionMetaRow` 标签 `rum.sessions.geo`。总览近期会话 `key: 'geoCountry'`，标题 `rum.overview.country`。总览「国家 / 地区」面板在 `overview/page.tsx` 的 `countryRows` | 详情和近期会话空值都是「—」。国家面板把空国家收成文案 `rum.overview.unknown`，即「(未知)」 | 无截断问题 | 采集端只读 `X-Geo-Country`、`X-Geo-City`：`deploy/rum/collector/internal/rum/components/farorumreceiver/receiver.go`。总览查询 `overview_country_query` 按 `geo.country.iso_code` 分组，空值仍会成一组 |
| 8 浏览次数 | 会话列表 `key: 'views'`；路由明细 `key: 'views'` | 都是 `tabular-nums` 的纯数字 | 无截断问题 | 两边都是 `count() if (rum.event.type:view)`，不是去重路径 |
| 9 页头指标 | `/rum/views`，`web/src/app/rum/views/page.tsx` 的 `mainExtra` | 三个 `button`，数字用 `formatMs` / `toFixed(3)`，颜色类来自 `toneTextClass(cwvTone(...))`。文案键 `rum.views.cwv.lcp`、`inp`、`cls` | 不是表格列 | `server/apps/rum/services/victoria_analytics.py` 的 `list_views` 里 `_avg`：对各路由已有的 `lcpP75` / `inpP75` / `clsP75` 求平均 |
| 10 CWV 分布 | 同上，`routeColumns` 的 `key: 'dist'` | 宽 140。组件 `web/src/app/rum/views/ui/distribution-bar.tsx`。条高 `h-1.5`。右侧百分比是 `w-7` 的 `goodPct`，类 `text-[11px] tabular-nums text-[var(--color-text-3)]`。缺失段类 `bg-[var(--color-text-4)]`，差段类 `bg-[var(--color-fail)]` | 百分比用良好数除以含缺失的总数 | `map_view_row` 的 `dist`。良好 / 需改进 / 差只数 `rum.vital.lcp`。`missing = views - rated` |
| 11 路由名和样本徽章 | 同上，`key: 'route'` | `ellipsis: true`。路径在 `code`，类 `truncate font-medium`。徽章是 `SemanticBadge`，文案 `rum.views.rootCause.lowSample`。`rootCauseTone` 在 `views < 20` 时直接返回 `lowSample` | 徽章和 `truncate` 挤在同一格，所以路径变成 `/rum/se...` | 全路径在 `code` 的 `title`，即 `rumRouteLabel(r.key)` |
| 12 指标「—」 | 同上，`key: 'lcp'`、`'inp'`、`'cls'` | `formatMs` 在值不是正数时返回「—」。CLS 用 `(clsP75 ?? 0) > 0 ? toFixed(3) : '—'`。颜色类 `toneTextClass` | 列宽 96 / 96 / 88 | 查询在 `view_stats_query`：`quantile(0.75, rum.vital.lcp/inp/cls)`。没有 vital 就是空，不是样式把数字藏了 |
| 13 走势 | 同上，`key: 'mom'` | 宽 96。`web/src/app/rum/views/ui/mom-cell.tsx` 里 `Sparkline` 的 `width={56}` `height={14}` `kind="area"`。列标题 `rum.views.mom.viewsDelta` | 没有数字，只有这条线 | `fill_view_sparks` 填的是各时间桶的浏览次数，没有环比 |
| 14 错误原文 | `/rum/errors`，`web/src/app/rum/errors/page.tsx` 的 `columns`，`key: 'message'` | 标题是 `Link`，类 `truncate`，列 `ellipsis: true`。隐私化时副标题文案 `rum.errors.privateMessage`（消息已隐私化），类 `truncate text-xs text-[var(--color-text-3)]` | 长原文被截成 `Failed to fetch RSC p...`。全句只在 `Link` 的 `title` 里 | 标题在 `isProtectedRumMessage` 为真时改用 `errorType`。判定是 `web/src/app/rum/sessions/lib/timeline-error.ts` 的 `/^message:[0-9a-f]+$/`。采集端 `sanitizeErrorMessage`：`deploy/rum/collector/internal/rum/components/farorumreceiver/diagnostics.go`。列表查询 `error_list_query` 不取 `rum.view.name` |
| 15 错误趋势 | 同上，`key: 'trend'` | 有 `sparkline` 时画 56×14 的 `Sparkline`，否则是类 `text-[var(--color-text-4)]` 的「—」 | 这次两行都是「—」 | `map_error_issue` 不返回 `sparkline`。`listErrors` 也不补。详情接口 `getErrorDetail` 才读 `sparkline` |
| 16 详情环境 | `/rum/sessions/:sessionId`，`SessionMetaRow` 标签 `rum.sessions.environment` | 值是普通文本，没有单独的颜色类 | 无截断 | `value={session.environment \|\| 'production'}`。字段空时显示 production |
| 17 体验健康 | `/rum/applications`，`web/src/app/rum/applications/page.tsx` 的 `columns`，`key: 'health'` | `SemanticBadge`。文案来自 `healthLabel`，颜色来自 `healthTone` / `toneSemanticPalette`。宽 104 | 会话数大于 0 且小于 5 时，文字固定为 `rum.applications.healthObserving`（观察中），颜色仍按 LCP / INP / 错误率 | `healthLabel`、`appExperienceTone`。LCP 来自 `catalog_health_query` 的全应用分位数，不是路由页头那种平均 |
| 18 漏斗留存 | `/rum/funnels`，`web/src/app/rum/funnels/funnels-workspace.tsx` 的 `stepColumns`，`key: 'retention'`。页头三格在同文件 `RumMetricGrid` | 条高 `h-2`，类 `bg-[var(--color-primary)]`，宽度是内联 `style.width`。右侧 `w-24 font-mono tabular-nums` 写 `次数 (百分比%)` | 首步人数为 0 时百分比写成 0%，不是「—」。页上没有写出比较窗口 | `runReach` 只传 `range` 和 `traffic`。`server/apps/rum/services/victoria_analytics.py` 的 `funnel_reach` 在 `windowSeconds` 缺省时用 1 小时。比较函数是 `funnel_reached` |
| 19 回放状态 | `/rum/sessions/:sessionId/replay`，`web/src/app/rum/sessions/[sessionId]/replay/page.tsx` | 文案 `rum.sessions.replayState` 后面直接拼 `manifest.state`。类 `font-medium text-[var(--color-text-1)]` | 英文枚举原样出现在「状态」后面 | 取值 `not-recorded`、`unavailable`、`missing`、`ready`：`server/apps/rum/services/replay_store.py`、`replay.py`、`query.py` 的 `empty_replay_manifest` |
| 20 失败空态 | `/rum/funnels` 的 `Empty` 文案 `rum.funnels.empty`。同一写法还有 `/rum/views` 的 `rum.views.empty`、`/rum/errors` 的 `rum.errors.empty`、`/rum/releases` 的 `rum.releases.empty`、`/rum/monitors` 的 `rum.monitors.empty`、`/rum/alert-events` 的 `rum.alertEvents.empty`、`/rum/compliance` 的 `rum.compliance.empty`、`/rum/setup` 的 `rum.setup.empty` | 失败后列表变空，于是显示「还没有」或「没有样本」 | 请求失败和真的没有数据用同一段 | 这些页的 `catch` 把数据设成 `null` 或 `[]`。`listEmptyUsesAnalyticsCopy` 只在 `analyticsUnavailable` 为真时换「分析不可用」文案，`page === null` 时不成立。会话列表和应用列表用 `RumPageError` |

## 待优化

### 1. 列表「用户」是哈希，按登录账号搜不到

实测：登录名 `admin` 存成 64 位哈希，列表显示 `912ef8795…53140d89`。筛选「用户 ID = admin」结果是 0 条。1586 条里 1214 条是这个哈希，372 条没有用户（登录之前）。

代码：采集端用 HMAC 把 `meta.User.ID` 收成 `rum.user.id`，原文不落库。列表筛选按这个字段做整词匹配，不会把输入再哈希一次。生成的接入片段不调用 `setUser`。`safeStableID` 只接受 `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`，邮箱里的 `@` 会被丢掉，结果仍是「匿名」。

做到：列表和搜索使用应用上报的登录账号；未登录才显示「匿名」；邮箱账号能留下。哈希只留在删除和内部关联，不作为支持看到的身份。

同一值还出现在会话详情侧栏、错误详情发生列表的「用户」列。合规删除的输入框要填原始终端用户 ID，控制面会再哈希一次；把列表上的哈希粘进去对不上库里的记录。

### 2. 列表「落地页」不是第一页

实测：会话 `7b1c9e4c3fbabd8bbadd85dbb37d8d59` 的视图顺序是 `/node-manager/cloudregion` → `/node-manager/cloudregion/node` → `/node-manager/collector`。列表落地页写成了 `/node-manager/collector`。

代码：会话聚合用 `values(rum.view.name)`，再取数组里第一个非空值。注释写明这个值不按时间排序。落地页下面的第二行是截断的会话 ID，不是页面。

另外，默认 npm 主片段不调用 `setView`，路径同步只在进阶片段里。用户截图里的「未知落地页」和「浏览 0、错误仍有数」对得上这条：没有视图事件时，落地页为空，浏览数也不增加。CDN 的 `initCoreRum` 会按 `location.pathname` 同步，所以本地列表没有复现「未知落地页」。

做到：落地页是这次会话按时间的第一页。主片段默认就记路径。视图名为空时，用页面地址的路径兜底，列表不再只显示「未知落地页」。

### 3. 列表「环境」画的是浏览器

实测：五条会话的「环境」列都是桌面图标加 Chrome。事件上的环境值是 `development`，列上没有。48 条视图事件都带 User-Agent。

代码：列标题是环境，渲染用的是 `userAgent`，经 `parseBrowser` 得到浏览器名。`rum.environment` 没有用到。会话结束记录的字段里没有 User-Agent。结束记录一旦成为列表来源，这一列会变成「—」。本地这次还没有 `session_end` 记录（维护进程没在跑），所以列表仍能从原始事件读到 Chrome，没有复现用户截图里的「—」。

做到：浏览器和环境分开。浏览器列在没有 User-Agent 时也不要整列变空；环境列显示 `development` / `production` 这类值。

### 4. 列表「操作」是回放入口，空着看不出来没录到

实测：五行「操作」都是「—」。回放索引 `ops:rum:v2:replay:sess:bklite-web:*` 是 0，MinIO `rum-replay` 对象是 0。回放导出队列文件自网关启动后没有再写入。同一时段网关日志有 admission Redis 超时。

代码：这一列不是点击次数。`hasReplay` 为真时放回放图标，否则是「—」。回放默认关闭；打开后默认抽样 `0.1`。本地为了体验把抽样调成 1，这只写在本机 `web/.env.local`，不是产品默认。即便如此，这次回放没有落盘，播放器没有素材。

做到：列表能区分没录到和可播放。抽中的会话必须落盘，并能从这一列或详情打开。默认抽样保持 10%。不按工单钉住某一次必录；没抽中时，用第 3 批的点击名称区分操作失误。

### 5. 点击没有记下来

实测：事件类型里没有 `action`。`custom` 13 条全是 `faro.performance.navigation`。详情「操作」数是 0。

代码：`getWebInstrumentations()` 里的用户动作只认被点元素自己的 `data-faro-user-action-name`，不往父节点找，也没有按钮文字兜底。`web/src` 里没有这个属性。

做到：不要求每个按钮先手工打标，就能在时间线上看到点了什么。这是判断操作失误的一条路；另一条是第 4 条的回放。两条至少要有一条能用。

### 6. 接口链路采到了，会话详情不展示

实测：`network` 620 条。例如 `GET /api/proxy/rum/sessions` 最慢约 21 秒且状态 200，`/api/proxy/console_mgmt/notifications/unread_count` 有状态 500。详情时间线的「网络」「控制台」都是 0。`console` 在库里有 539 条。

代码：`session_journey` 只把 `view`、`action`、`error`、`vital` 填进返回值，`network` 和 `console` 数组保持空。采集端已经把地址、发起方式、状态码、耗时写在 `rum.network.*`。

做到：会话时间线放出这些接口，至少有地址、状态码、耗时。用来判断慢在页面还是某个接口。控制台输出同样从已有事件里展示，不要再采集一套。

### 7. 没有 IP，不能按 IP 缩小范围

实测：1586 条事件的 `geo.country.iso_code` 都是空。

代码：采集端只读可选的 `X-Geo-Country`、`X-Geo-City`，不记客户端地址。本地网关前面没有填这两个头。

做到：网关记下客户端 IP。支持可以按 IP 筛选，打开单条会话再看。列表不必把所有人的 IP 铺开。共用出口后面仍然不能单靠 IP 定到人，所以它排在账号后面。

应用总览的「国家 / 地区」把空国家收成一组「(未知)」，读起来像定位失败。近期会话的「国家/地区」列则整列是「—」。没有地理信息时不要写成一个国家。

### 8. 「浏览」是事件次数，同一页会重复计数

实测：浏览 40 的那条会话有 11 个不同路径，其中 `/rum/views` 和 `/rum/sessions` 各 8 次。数字和 `rum.event.type=view` 的条数一致，不是算错。

做到：列的含义让人看得出来是「打开次数」还是「不同页面数」。会话列表、路由表、应用总览的浏览 KPI、会话详情的浏览 KPI 用同一套说法。不挡住上面几条，优先级靠后。

### 9. 路由明细页头的 LCP / INP / CLS 不是全站 P75

实测：页头 `22916ms LCP`、`194ms INP`、`0.001 CLS`。库里 LCP 只有 2 个样本，分属两条路由：`/rum/sessions` 4444ms、`/node-manager/collector` 41388ms。二者平均正好是 22916。INP 194 是 5 条路由 P75（584、144、128、64、48）的平均。CLS 0.001 是 3 条路由 P75（0.0025、0.0005、0.0004）的平均。

代码：`list_views` 的汇总用各路由已有 P75 做算术平均，空值不参与。一次 41 秒的样本和一次 4 秒的样本权重相同，浏览多的路由也不会把没有 LCP 的路由拉进来。页头文案仍写成 LCP / INP / CLS，读起来像全站 P75。

做到：页头是全站这一窗口的 P75，并带上样本数。没有样本时显示「—」，不要用少数路由的平均值冒充。

### 10. 「CWV 分布」的 0% 把「没采到」显示成「良好为 0」

实测：`/rum/sessions` 浏览 11，LCP 样本 1 且大于 4 秒，分布应是 1 条差、10 条缺失。`/rum/views` 浏览 9，LCP 样本 0。这两种行的百分比都是 0%。只有 `/node-manager/collector` 这种「1 次浏览、1 条差 LCP」才是整条变红。

代码：良好 / 需改进 / 差只按 LCP 阈值计数，不含 INP、CLS。百分比是良好数除以「浏览数」，缺失也算进分母。所以没有 LCP 的路由百分比是 0，条形主体是灰色「缺失」。

做到：百分比只在有 LCP 样本时表示良好占比；没有样本时显示缺失，不要显示 0%。列名如果只统计 LCP，就不要叫完整的 CWV 分布。

### 11. 浏览不到 20 就一律「样本不足」，路由名被挤没

实测：17 条路由的浏览都小于 20，路由列全部挂着「样本不足」。`/node-manager/collector` 的 LCP 41388ms 已经是差，徽章仍是样本不足，把「体验偏差，需排查」盖住了。徽章和路径挤在同一格，路径变成 `/rum/se...`，`/rum/sessions`、`/rum/sessions/:id`、`/rum/setup` 分不清。悬停 title 里有全路径。

代码：`rootCauseTone` 在 `views < 20` 时直接返回样本不足，不再看 LCP / INP。路由列 `ellipsis`，宽度让给后面的固定列。

做到：样本少可以标注，但已经超过差阈值的指标仍要标出来。路由列留得下完整路径，至少不要靠截断后的前几个字符区分行。

### 12. 多数路由的 LCP / INP / CLS 是「—」，不是这些页没有打开

实测：`/rum/views` 浏览 9、会话 2，三项都是「—」。全表 17 条路由里只有 2 条有 LCP、5 条有 INP、3 条有 CLS。有数的那几格，P75 往往只有 1 个样本，例如 41388ms 就是那一次打开。

代码：指标来自 `rum.vital.lcp` / `inp` / `cls`。没有对应 vital 事件时 `formatMs` 显示「—」。前端路由切换经常不再产生新的 LCP，所以列表里大部分打开过的页面没有 LCP。

做到：有样本时标出样本数，1 个样本不要只写成 P75。没有 LCP 时和「页面没被访问」区分开。判断页面慢，还要能回到会话时间线上的 TTFB / FCP，不能只靠这一列。

### 13. 「走势」看不出涨跌

实测：每行都有一条很矮的面积图，形状差不多。这次访问挤在短时间里，分桶之后多数桶是 0。

代码：这列是浏览次数按时间桶的 sparkline，宽 56、高 14，没有起止数字，也没有环比。列名来自 `viewsDelta`，图上没有 delta。

做到：要么标出这段窗口浏览是升是降，要么不要用一条看不出刻度的线占一列。优先级靠后。

路由明细里这次不必改的列：浏览、会话的数字和库里的视图条数、去重会话数一致。终端占比全是桌面 100%，和这次只有桌面 Chrome 一致；非移动端都会被算进桌面。

### 14. 错误列表看不出这是哪一页的什么错

实测：窗口内 2 条错误。16:01 那条类型是 `Error`，发生在 `/rum/views`，原文已被收成 `message:5cca791b1946c555`，列表标题只剩「Error」，副标题是「消息已隐私化」。15:30 那条原文还在：`Failed to fetch RSC payload for http://localhost:3000/node-manager/collector...`，发生在 `/node-manager/cloudregion/node`。列表把这句截成 `Failed to fetch RSC p...`，也没有单独的页面列。

代码：采集端只保留符合 `Error:` / `Exception:` 开头，或 `failed to fetch`、`loading chunk`、`script error`、`resizeobserver loop` 这类模板的原文；其余整句换成 `message:` 加哈希，库里已经没有原文。列表在哈希上只显示错误类型。`error_list_query` 不查询 `rum.view.name`，所以页面不会出现在这一列。

做到：列表能看出错误发生在哪个页面。还能读的原文不要只剩类型名加「消息已隐私化」。含地址的长句在格子里留得住页面路径，不要截在 `RSC p`。密钥、邮箱继续脱敏。

### 15. 错误列表的「趋势」没有数据

实测：两行趋势都是「—」。次数、会话、最近出现是有数的，所以不是这条错误不存在。

代码：趋势格只在 `issue.sparkline` 有长度时画图。列表映射 `map_error_issue` 不带这个字段，所以这一列在列表上一直是「—」。详情接口才返回 `sparkline`。

做到：列表要趋势，就把次数按时间填进这一列；不需要就拿掉，不要占一列空的「—」。优先级靠后。

错误列表里这次不必改的列：应用、会话、次数、最近出现、状态、操作。两行都是 `bklite-web`、1 个会话、1 次、状态「未处理」，和库里的两条事件一致。用户数 1 是去重后的用户标识个数，数字对；标识仍是条目 1 的哈希，这里看不出账号。

### 16. 会话详情把空环境写成 production

代码：详情侧栏「环境」是 `session.environment || 'production'`。字段为空时页面显示 production。这次本地事件带的是 `development`，所以侧栏是对的；缺省分支仍会把没上报环境的会话说成生产。

做到：没有环境值时显示「—」，不要默认成 production。

### 17. 应用列表用「观察中」盖住已经很差的体验

代码：应用已启用且会话数大于 0、小于 5 时，健康徽章的文字固定为「观察中」。颜色仍走 `appExperienceTone(lcpP75, inpP75, errorRate)`，LCP 很差时会是红底配「观察中」。应用列表的 LCP / INP 来自 `catalog_health_query` 的全应用分位数，数字本身不是路由页头那种平均。

做到：样本少可以标「样本少」，但不要拿掉已经算出来的好坏。徽章文字和颜色说同一件事。

### 18. 漏斗不写出 1 小时窗口，没人进入时留存显示 0%

代码：页面请求只传 `range` 和 `traffic`。`funnel_reach` 在没有 `windowSeconds` 时用 1 小时，`funnel_reached` 只统计第一步起 1 小时内走到的后续步骤。页上没有这句话。流转留存在首步人数为 0 时写成 `0 (0%)`；页头转化率在同一情况下是「—」。

做到：页面写明比较窗口，并让它跟所选时间范围说得通。没有人进入时留存显示「—」或「无匹配」，不要显示 0%。

### 19. 回放页把状态枚举原文显示出来

代码：回放页「状态」后面直接拼 `manifest.state`。取值是 `not-recorded`、`unavailable`、`missing`、`ready`。空列表文案「暂无可用回放」本身清楚，状态这一行不清楚。

做到：「状态」用中文说明未录制、未就绪或可播放。

### 20. 列表请求失败时显示成「还没有数据」

实测：`GET /api/proxy/rum/funnels` 曾在接口超时后返回 500。页面 `catch` 把列表设成空数组，于是出现「还没有漏斗」。同一失败还会弹出 `message.error`，开发态把它记成一条 Issue。接口恢复后再打开，列表请求 200，空列表不再报错。

代码：漏斗、路由、错误、版本、监控、告警、合规、接入这几页的 `catch` 把结果设成 `null` 或 `[]`，接着走「还没有」或「没有样本」。`listEmptyUsesAnalyticsCopy` 只在返回体带 `analyticsUnavailable` 时才换「分析不可用」。会话列表和应用列表在 `page === null` 时用 `RumPageError`。`web/src/app/rum/__tests__/four-state.test.ts` 禁止其余页面渲染 `RumPageError`。

做到：请求失败和真的没有数据分成两句。失败走这些页面已有的「分析不可用」空态，不新加 `RumPageError`。会话列表和应用列表保持现在的失败页。成功且条数为 0，才显示「还没有」或「没有样本」。

## 扫过且这次不另记

列和字段对得上、空值也没有改写成另一种结论的页面：

- `/rum` 只跳到 `/rum/applications`。
- 应用列表的会话、错误率（出错会话 / 总会话）、浏览趋势、LCP P75、INP P75。SDK 没有版本时写「未上报」。
- 应用总览的设备、环境。版本面板只统计带 `rum.release` 的事件，本地没上报版本时面板为空，这是对的。近期会话的落地页、国家见条目 2、7。
- `/rum/applications/:name` 只跳到接入配置。接入配置的状态、Origin 个数、最近接收。
- 版本列表按已上报的 `rum.release` 分组，不会造出一条空白版本。
- 错误详情标题和列表用同一套隐私化。发生列表的用户列见条目 1。没有回放时操作是「查看会话」。
- 告警、监控的列是名称、条件、状态、处理人、时间，没有把空数据画成别的指标。请求失败被显示成「还没有」见条目 20。
- 合规列表的提交时间、应用、填入的用户 ID、状态。删除范围目前创建时固定为全部，列上写「全部 RUM 数据」和这一条一致。输入框和哈希的关系见条目 1。

## 审核后的实现约束

2026-12-01 对照当前代码审核。下面与上面「代码」段冲突时，以本节为准。产品范围不变。

- 会话列表在窗口内已有 `session_end` 时走 `server/apps/rum/services/session_records.py` 的 `read_session_page`，否则走 `logsql_stats._SESSION_STATS`。账号和第一页要同时改这两条读路径，以及 `deploy/rum/collector/internal/rum/components/rumsessionprocessor` 写入结束记录的快照。只改原始事件的 `values()` 时，已结束会话仍是哈希和错误落地页。
- 诊断段第 2 条「主片段不调用 `setView`」已被 2026-11-30 接入改动取代。`server/apps/rum/services/snippets.py` 的 npm / react 主片段和 CDN 已经按路径 `setView`。第 1 批不重做，也不要把路径同步移回进阶片段。
- 页头 P75 有两条平均：`victoria_analytics.list_views` 的 `_avg`，以及聚合覆盖 `aggregate_reads._merge_views` 的 summary。两条都改成当前窗口全部 vital 样本的 P75 和样本数。只改一条时，聚合打开后页头仍是各路由 P75 的平均。
- 登录名放行 `@` 只用于登录账号材料。`safeStableID` 继续用于会话 ID 等现有标识，不放宽。
- `rum.client.ip` 取 Edge 转发给网关的客户端地址，只信任这一跳。浏览器经 Edge 转到 `:4319`，网关的 TCP 对端是 Edge。不用浏览器 payload 里的地址。没有转发头时用 TCP 对端。
- 点击命名放在 `packages/bklite-rum-sdk`，生成片段和 CDN 使用它，并关闭 Faro 自带 user action，避免一次点击记两条。不要只改 `web/public/rum/bklite-rum-sdk.js` 里打包进去的 Faro 函数。
- 不回补旧哈希、旧 `message:` 和没记过的 IP。第 4 批不增加按工单必录，默认抽样保持 10%。

## 批次

四批都做，从第 1 批做到第 4 批。同一批里的任务一起验收。改界面时仍用上面的定位表。样式只负责格子怎么画。账号、第一页、页头 P75、网络页签要改的是同一行里的数据字段。

### 第 1 批. 找到这次访问

这一批做完，支持用账号能找到会话，能看出第一页、接口慢不慢、错误发生在哪一页。

#### 账号（条目 1）

列表、详情、错误发生列表和筛选展示应用上报的登录账号。未登录显示「匿名」。64 位哈希不出现在这些位置。

数据：

- 新增 `rum.user.login`。值来自 `setUser` 传入的登录账号，去掉首尾空白，最长 128，允许 `@`。命中现有密钥或 JWT 规则的值不写入。
- `rum.user.id` 仍是这段登录账号的 HMAC，算法继续用 `DeriveIdentityKey`（kind 为 user）。删除、围栏和内部关联只用哈希。
- 含 `@` 的账号要能进入这段材料。现在的 `safeStableID` 会把它滤成空，结果是列表「匿名」，删除也对不上。
- 没有 `rum.user.login` 的旧事件继续显示「匿名」。筛选 `admin` 找不到它们。

页面：

- 会话列表 `key: 'user'`、详情侧栏「用户」、错误详情发生列表 `key: 'userId'`：有 login 显示 login，没有则「匿名」。详情空值与列表统一用「匿名」。
- 会话筛选和错误列表的用户条件匹配 `rum.user.login`。输入完整哈希时仍可匹配 `rum.user.id`，用来打开旧链接。
- 合规删除框占位改为填写上报的登录账号。控制面继续对填入的原文做 HMAC。把哈希粘进去仍然对不上。
- 主接入片段在注释里给出登录成功后的 `setUser`。不从 cookie 或 localStorage 推断账号。控制台现有上报继续传 username。

验收：新会话上报 `admin` 后，列表、筛选、详情和错误发生列表都是 `admin`。含 `@` 的账号同样可见、可搜，删除框填写该账号能对上。旧会话仍是「匿名」。

#### 第一页（条目 2）

落地页是该会话按时间最早的一页。会话列表和应用总览近期会话用同一个值。

数据：

- 取该会话 `_time` 最早的 `view` 的 `rum.view.name`。
- 名为空时，用 `rum.page.url` 的路径。
- 两者都没有，才显示「未知落地页」。
- 不再用 `values(rum.view.name)` 的任意一项。`session_end` 若成为列表来源，写入时保存这个第一页。

页面：

- 主片段（npm / react，不只进阶片段）在加载和 history 变化时 `setView`，规则与 CDN 的 `syncViewFromLocation` 相同。
- 落地页格子第二行仍是截断会话 ID，前面加「会话」，避免被读成路径的一部分。

验收：先打开 `/node-manager/cloudregion`、再进入 `/node-manager/collector` 的新会话，两处落地页都是 `/node-manager/cloudregion`。只装主片段时，列表能看到路径。

#### 接口与错误列表（条目 6、14、15）

会话详情展示已经采到的接口和控制台输出。错误列表能看出页面；可读原文在格子里留得住路径。

数据：

- `session_journey` 把已查到的 `network`、`console` 事件填进现有的两个数组。不新采集一套。
- 网络行使用 `rum.network.url`、`rum.network.status`、`rum.network.duration`、`rum.network.initiator` 和时间，按时间排序。
- 控制台行使用 `rum.console.level`、`rum.console.message` 和时间，沿用现有脱敏。
- 条数超过现有 `JOURNEY_EVENT_LIMIT` 时，沿用 `truncated`，页签写明只显示前 N 条。
- 错误列表增加该指纹在窗口内最近一次的 `rum.view.name`。`count_uniq(rum.view.name)` 大于 1 时，记「另有 n 个页面」。不用 `values()` 的任意一项当页面。
- 采集端对未知原文的哈希保持不变。已经收成 `message:` 的历史错误不能还原。

页面：

- 详情「网络」「控制台」页签使用上面两个数组。现有页签不用换一套组件。
- 错误列表增加页面列。可读原文用中间截断，`title` 放全文。已隐私化的行标题用错误类型，副标题保持「消息已隐私化」，页面仍在页面列。
- 错误列表去掉「趋势」列。详情里的 sparkline 保留。

验收：有慢请求的会话，网络页能看到地址、状态码和耗时，包括那条状态 200、约 21 秒的 `/api/proxy/rum/sessions`。错误列表能看到 `/rum/views` 和 `/node-manager/cloudregion/node`。`Failed to fetch` 的格子里能看到页面路径。哈希那条仍是「消息已隐私化」，同时有页面。

### 第 2 批. 数字和文案与数据一致

这一批不改变「能不能找到这次访问」。它让页头、分布、列名和漏斗不再把另一种情况显示成当前这个数。

#### 路由指标（条目 9、10、11、12、13）

页头是当前窗口全部 Web Vitals 样本的 P75。分布里的百分比只在已评级样本上计算。路由名不被样本徽章挤掉。

数据：

- 页头 LCP、INP、CLS 改为当前窗口全部 vital 样本的 `quantile(0.75)`，并带上样本数。样本数为 0 时，汇总值是空，不是 0。
- 不再对各路由已有的 P75 做平均。
- 分布的良好、需改进、差只数 `rum.vital.lcp`。缺失数仍是浏览数减已评级数，但不进入百分比分母。

页面：

- 页头写出指标、数值和样本数。没有样本时显示「—」。
- 百分比等于良好 /（良好 + 需改进 + 差）。缺失用灰色段和「缺失 n」表示。已评级样本为 0 时，百分比是「—」。
- 路由列只放路径，全文留在 `title`。已有较差或需改进的 vital 时，徽章写这个结论，样本数写在旁边。没有这类 vital 且浏览少于 20，才写「样本不足」。
- LCP、INP、CLS 空值保持「—」。列说明写「无样本」。
- 走势列写出末桶相对首桶的浏览差。不足两个桶时为「—」。小图可以留在数字旁边。

验收：用只有两条 LCP 样本（4444ms 与 41388ms）的同类窗口时，页头 LCP 是这两条样本的 P75，并标出样本数 2，不再显示 22916ms。没有 LCP 的路由，分布百分比不是 0%。路径 `/rum/sessions` 不被徽章截成 `/rum/se...`。

#### 列的含义（条目 3、4、8、16、17、19）

这些只改列所读的字段和文案。数字含义已经对的，不改计算。

- 环境列读 `rum.environment`，空为「—」。详情去掉空值时写成 `production` 的分支。
- 浏览器单独一列，继续用 `parseBrowser`。`session_end` 记录带上 `user_agent.original` 和 `rum.environment`，避免结束记录成为列表来源后两列变空。
- 会话列表、路由表、应用总览浏览 KPI、会话详情浏览 KPI 的「浏览」改名为「打开次数」。数字仍是 view 事件条数。
- 「操作」改名为「回放」。没有回放时写「未录制」。
- 回放页状态用中文：`not-recorded` 未录制，`unavailable` 暂不可用，`missing` 未找到，`ready` 可播放。
- 应用健康：已有 LCP、INP 或错误率结论时，文字用这个结论，颜色与文字一致。会话少于 5 时另加「样本 n」。没有任何评级时才写「观察中」。

列表写「未录制」只表示这次会话没有可播放的录像。录像能不能落盘是第 4 批。

#### 漏斗与失败空态（条目 18、20）

转化窗口与页面上选择的时间范围一致，失败和空列表分开。

- 请求带上 `windowSeconds`，等于当前所选时间范围的秒数。页面写明：从第一步起，在所选时间范围内完成后续步骤。
- 不再使用缺省的 1 小时。
- 第一步人数为 0 时，流转留存显示「—」。页头转化率同样是「—」。
- 漏斗、路由、错误、版本、监控、告警、合规、接入在请求失败时走已有的「分析不可用」空态，不显示「还没有」或「没有样本」。这些页面不新加 `RumPageError`。会话列表和应用列表保持现有失败页。请求成功且条数为 0，才显示原来的空列表文案。

验收：时间窗显示 1h、24h、7d，与查询取值相同。所选范围是 24h 时，1 小时 10 分才到达下一步的会话计入转化。上述列表接口失败时看不到「还没有」或「没有样本」。

### 第 3 批. 缩小范围，看见点击

第 1 批已经能按账号找到会话。这一批补上没有账号时的 IP，以及点击名称。

#### 点击（条目 5）

点击名不依赖每个控件事先打点。

- 先取被点元素自身或祖先的 `data-faro-user-action-name`。
- 没有该属性时，对 `button`、`a`、`[role=button]` 取可见文本，截断，并走现有邮箱和密钥脱敏。
- 详情「操作」计数等于这些 action 事件的条数。时间线的操作页签展示名称和时间。

验收：未打点的按钮点击后，会话详情的操作数大于 0，名称是按钮上的文字。密钥和邮箱不会出现在名称里。

#### IP 与国家（条目 7）

IP 用来缩小范围，不铺进会话列表。

- 网关在接收时记录对端地址，写入 `rum.client.ip`。不采用浏览器自己报的地址。
- 会话列表不加 IP 列。会话筛选和详情侧栏显示该地址，权限与打开会话相同。
- 总览「国家 / 地区」：没有 `geo.country.iso_code` 的流量不显示成「(未知)」。一个国家都没有时，面板文案是「未采集地理信息」。
- 近期会话的国家列空值保持「—」。
- 已入库事件没有 `rum.client.ip`。

验收：新事件能按 IP 筛到会话，详情能看到该地址，列表没有 IP 列。没有地理头时，总览不出现「(未知)」。

### 第 4 批. 回放能播放

按会话抽样，默认抽样保持 10%。被抽中的会话必须进入索引和对象存储，回放页能播放。没有抽中的会话，列表保持第 2 批的「未录制」。不要求每个会话都录，也不增加按工单指定某次会话必录。没抽中时，用第 3 批的点击名称区分操作失误。

验收：抽中的一条新会话，列表「回放」能打开，播放页状态是「可播放」。未抽中的会话显示「未录制」，状态不是英文枚举。

## 不在这次范围

- 把每次访问都做成回放。
- 按工单指定某次会话必录。没抽中的会话用点击名称区分操作失误。
- 在会话列表上公开所有访问者的 IP。
- 用 IP 单独认定自然人。
- 改会话时间线上已经能读的那条 `Failed to fetch` 原文，以及页面耗时的展示。这两项这次已经够判断那一次是真慢、真报错。错误列表里被收成哈希的另一条不在此列，见条目 14。
