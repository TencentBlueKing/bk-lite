# 应用接入 RUM

本文只写「把一个已有网站接到已经可用的 RUM」。数据面、NATS 账号、Edge 路由和密钥文件见 [OPS-DEPLOY.md](./OPS-DEPLOY.md)，过不过看 [ACCEPTANCE.md](./ACCEPTANCE.md)。

149 环境上用本机 `web`（`pnpm dev`，`http://localhost:3000`）走过一遍：控制台应用 `aaa` 从「未接入」变成「已接入」，采集请求返回 202，自检为「RUM 已接通」。

## 前提

- 控制台能打开「集成 → 接入」，应用列表能读出来。读不出来时先看控制面，不要改站点。
- 浏览器能访问 `https://<控制台>/rum/v1/collect` 和 `/rum/bklite-rum-sdk.js`。
- 被接入的页面必须是安全上下文。`https://`、`http://localhost`、`http://127.0.0.1` 可以。`http://` 加局域网 IP 不行，SDK 里的 `crypto.randomUUID` 不存在，初始化直接失败。

## 流程

```text
控制台创建应用
  -> 填写精确 Origin 并保存
  -> 确认 Browser Key 和每分钟预算
  -> 把片段放进站点入口
  -> 用允许的 Origin 打开页面
  -> 接入页自检变为「RUM 已接通」
```

### 1. 创建应用

在「集成 → 接入」进入应用。还没有应用时，先到应用页创建。应用名会写进上报，必须和片段里的 `app.name` 一致。

### 2. 填写 Origin

在接入页第 1 步保存「允许的 Origin」。

- 写成 `协议://主机[:端口]`，不要带路径、查询或通配符。
- 浏览器地址栏里的源必须和这里逐字相同。`http://localhost:3000` 和 `http://127.0.0.1:3000` 是两个 Origin，用哪个就填哪个；两个都要访问就两条都保存。
- 保存后再打开被接入的页面。保存前发出的请求会被拒绝。

### 3. 确认密钥和预算

第 2 步的 Browser Key 只属于这个应用，会出现在前端代码里。

第 1 步的每分钟预算里，「请求数」是采集 HTTP 请求次数，不是页面浏览次数。一次打开页面会连续发出多笔 `/rum/v1/collect`。请求数设成 1 时，第一笔可以是 202，同一分钟里其余都是 429。产品默认是每分钟 6000 次请求。真实站点不要留在 1。

### 4. 安装片段

普通第三方站点用接入页第 3 步的 CDN 片段，放进站点入口：

```html
<script src="https://<控制台>/rum/bklite-rum-sdk.js" crossorigin="anonymous"></script>
<script>
  initCoreRum({
    app: { name: "<应用名>", environment: "production" },
    endpoint: "https://<控制台>/rum/v1",
    apiKey: "<Browser Key>",
    replay: false,
  })
</script>
```

用打包工具构建的站点也可以选 NPM 页签。片段第一行是安装命令，SDK 从控制台下载：`npm install https://<控制台>/rum/bklite-rum-sdk-<版本>.tgz …`，不在 npm 公开源上。控制台使用自签证书时，安装前把签发 CA 指给 npm：`NODE_EXTRA_CA_CERTS=<CA 证书路径> npm install …`。平台升级后按新片段更新安装地址，旧版本的 tgz 不保留。

本仓库的 `web` 已经在根布局挂了 `RumBootstrap`，不要再贴一段脚本。在 `web/.env.local` 写这三项，然后重启 `pnpm dev`。缺任何一项时接入保持关闭。

| 变量 | 值 |
| --- | --- |
| `NEXT_PUBLIC_RUM_APP` | 控制台里的应用名 |
| `NEXT_PUBLIC_RUM_ENDPOINT` | `https://<控制台>/rum/v1` |
| `NEXT_PUBLIC_RUM_API_KEY` | 该应用的 Browser Key |
| `NEXT_PUBLIC_RUM_TRACING` | 设为 `1` 时加载 `bklite-rum-tracing.js`，给同源请求加 `traceparent`。缺省关闭 |

`NEXT_PUBLIC_RUM_ENVIRONMENT` 可选，不写时是 `development`。SDK 由本机 `web/public/rum/bklite-rum-sdk.js` 提供，采集仍发到上面的 endpoint。

本地 Next 开发服务器请用 `http://localhost:3000` 打开。用 `http://127.0.0.1:3000` 时，开发资源会被当成跨源拦住，页面停在加载中。

### 关联 APM 调用链

接入页第 3 步把两件事分开。上方「线上已关联 / 线上未关联」看的是最近 1 小时已经上报的网络请求里有没有调用链，和开关位置无关。下方「关联 APM 调用链」默认关闭，只决定即将复制的片段写不写 `traceparent`；刷新后回到关闭，也不会改已经部署的页面。打开并部署后，被抽中的 RUM 会话会在请求上带 `traceparent`，会话详情的网络行可以跳到 APM 里的同一条调用链。没有被抽中的会话不带头，后端按自己的采样率决定记不记。

打开之后：

- 同源请求总会带头。跨域只对列出的源带头。源写成 `协议://主机[:端口]`，不要带路径、查询或片段，最多 20 个。
- 只有会话采样命中时才写 `traceparent`，标志位是 `01`。没有单独的浏览器追踪采样率。被抽中会话发出的请求，后端全部记录，APM 接入页上的采样率不作用于这些请求。
- 浏览器 Span 不会上传，也不会出现在 APM 调用链里。调用链从后端的入口 Span 开始。
- CDN 片段会多加载 `bklite-rum-tracing.js`。NPM / React 从 `bklite-rum-sdk/tracing` 引入，并设置 `trackResources: false`。fetch / XHR 的网络行改由追踪事件提供。SDK 初始化之前发出的请求，以及 `sendBeacon`，不再有网络行。

跨域接口要允许 `traceparent` 和 `tracestate`，否则浏览器会在预检失败后取消请求。例如：

```http
Access-Control-Allow-Headers: traceparent, tracestate
Access-Control-Allow-Origin: https://shop.example.com
```

`Access-Control-Allow-Origin` 不能是 `*`，否则浏览器不接受带凭证或自定义头的响应。先把源加进片段，再放行这两个头。

哪些后端能接上这条链：

| 接入方式 | 能否接上 |
| --- | --- |
| 零代码探针（Java、Python、Node.js、.NET、PHP、Ruby 等接入页自动探针） | 能。探针从请求头提取上下文 |
| Go | 能，但要按接入页示例在 `otel.SetTracerProvider` 旁设置 `TraceContext` + `Baggage` 传播器，并用 `otelhttp` 包住入口 |
| C++、Erlang、Swift | 示例不会自动接上。要在 HTTP 入口用该 SDK 的标准接口从请求头提取上下文 |
| OBI eBPF | 不承诺能接续浏览器传来的 `traceparent` |

### 5. 打开页面并自检

用第 2 步保存的 Origin 访问一次站点。然后回到接入页第 4 步。

通过时：

- 浏览器里 `/rum/v1/collect` 返回 202。
- 自检文案是「RUM 已接通，已收到并可查询该应用的 RUM 数据」。
- 接入列表状态为「已接入」，「最近接收」是刚才的时间。

「已接入」表示最近 15 分钟内网关接收和落库都成功。超过这个窗口会回到「未接入」，不表示配置被删掉。

## 对不上号时看哪里

| 现象 | 原因 |
| --- | --- |
| 页面能开，但没有发往 `/rum/v1/collect` 的请求 | HTTP 局域网地址不是安全上下文，或本仓库前端三项环境变量没写全 |
| 请求 4xx，且 Origin 与控制台不一致 | Origin 没保存，或打开的地址和保存的源不是同一个 |
| 第一笔 202，随后同一分钟大量 429 | 每分钟请求数太小 |
| 自检一直「等待数据」 | 页面没有用允许的 Origin 访问，或网关还没收到保存后的配置 |
| 登录页提示登录方式失败或登录已过期 | 本机 `NEXTAPI_URL`、`NEXTAUTH_SECRET` 没配。这是控制台自己的登录，不是 RUM 采集 |
