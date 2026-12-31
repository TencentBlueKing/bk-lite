# Web 控制台、移动端与嵌入式对话

代码基线 `0d906e18`。定位客户端问题先看请求从哪里发出。控制台常规请求经 Next.js 代理。移动端在浏览器和 Tauri 宿主中选择不同传输方式。嵌入式对话由宿主提供身份和接口，平台模式支持服务器后台轮次。

```mermaid
flowchart TD
    W["Web 页面"] --> A["共享请求客户端"]
    A --> P["Next.js 代理"]
    W --> G["控制台右侧对话"]
    G -->|有后台轮次配置| R["提交指令并按游标读取"]
    R --> P
    P --> D["Django 应用接口"]
    M["移动端页面"] --> H["H5 浏览器请求"]
    M --> T["Tauri 原生代理"]
    H --> N["H5 镜像的 Nginx 代理"]
    T --> I["配置站点的代理入口"]
    N --> D
    I --> D
    E["嵌入式对话的直接流模式"] --> S["宿主配置的 SSE 地址"]
    D -->|后台轮次| O["OpsPilot 运行与事件"]
```

## 控制台如何选择页面

[Web 根布局](../../../web/src/app/layout.tsx#L466)装配会话、语言、主题、控制台偏好和认证上下文。各应用在 [App Router](../../../web/src/app/) 维护自己的页面、菜单与接口。页面状态和交互规范见 [Web 设计](../../../web/DESIGN.md)。

[常规页面](../../../web/src/app/layout.tsx#L250)等权限和菜单加载后再决定去向。配置菜单覆盖路径但用户缺少访问权时进入 `/no-permission`。配置没有覆盖路径时进入 `/no-found`。独立看板和模块链接等路径跳过此处判断。查看具体资源还要核对[服务端授权](system-mgmt.md#菜单权限与组织数据范围)。

## 请求如何到达业务接口

1. [共享 Axios 客户端](../../../web/src/utils/request.ts#L159)以 `/api/proxy` 为基础地址。普通请求附带 Bearer 令牌和语言信息，令牌缺失时在发送前拒绝。大屏展示请求保留 Cookie，移除授权头。
2. [Next.js 代理](../../../web/src/app/%28core%29/api/proxy/%5B...path%5D/route.ts#L70)移除代理前缀，补齐末尾斜线，保留查询参数，转发至 `NEXTAPI_URL` 下的 `/api/v1`。收到 SSE 响应后清除等待响应的定时器。[断开传播](../../../web/src/utils/proxyTimeout.ts#L55)对 OpsPilot 路径作例外处理，其他路径会把客户端取消传给上游请求。
3. [响应处理](../../../web/src/utils/request.ts#L284)遇到普通接口的 401 时触发[会话过期处理](../../../web/src/utils/sessionExpiry.ts#L48)，大屏展示请求例外。460 会触发退出和跳转。排查会话失效时先区分请求根本没发出、代理中断和业务接口明确拒绝。

## 移动端如何恢复会话

[移动端布局](../../../mobile/src/app/layout.tsx)通过 [AppProviders](../../../mobile/src/app/app-providers.tsx#L41)独立装配[导航与返回栈](../../../mobile/src/navigation/mobile-back.tsx)、语言、认证、应用可用性和会话。Web 菜单不能用来推断移动端入口。

两种环境的[业务地址](../../../mobile/src/api/request.ts#L52)都使用 `/api/proxy`。[构建配置](../../../mobile/scripts/mobile-build-config.mjs#L50)让 H5 使用同源地址，Tauri 使用 `NEXT_PUBLIC_API_URL` 并配置允许的主机。[H5 镜像中的 Nginx](../../../mobile/nginx.h5.conf#L155)把业务请求转给 Server 的 `/api/v1/`，认证请求另发往 Web。[Next.js 重写](../../../mobile/next.config.ts#L45)仅用于开发环境。

| 运行环境 | 登录恢复与传输 |
|---|---|
| H5 | [初始化](../../../mobile/src/context/auth.tsx#L319)通过 [H5 会话](../../../mobile/src/auth/h5Auth.ts)恢复令牌。缺少会话时可尝试 IM 静默登录。[普通请求](../../../mobile/src/utils/tauriFetch.ts#L8)使用浏览器 `fetch`，流请求从响应体逐块读取。 |
| Tauri | [启动时](../../../mobile/src/context/auth.tsx#L305)从[安全存储](../../../mobile/src/utils/secureStorage.ts)取得本地凭据并验证。[请求桥接](../../../mobile/src/utils/tauriApiProxy.ts#L91)向 Rust 注册可取消请求。[流接口](../../../mobile/src/api/request.ts#L318)通过[原生代理](../../../mobile/src-tauri/src/api_proxy.rs#L452)接收分块，原生层校验目标主机并处理取消。 |

[移动端的 401 处理](../../../mobile/src/api/request.ts#L62)先比对发请求时和当前的令牌，避免旧响应清除新会话。同一时间收到的多次未授权响应共用一次失效处理。

## 右侧对话如何持续更新

[控制台集成](../../../web/src/app/%28core%29/components/global-webchat/index.tsx#L34)配置应用、会话、历史消息和执行接口。[挂载时](../../../web/src/app/%28core%29/components/global-webchat/index.tsx#L181)传入用户、组织、语言、凭据和页面上下文采集函数。[上次选择](../../../webchat/packages/webchat-core/src/platform.ts#L335)按用户和组织区分。切换选择或恢复本地状态后，服务端仍独立检查会话归属。

[聊天组件](../../../webchat/packages/webchat-ui/src/Chat.tsx#L1009)在配置 `sseUrl` 后才发起远程对话。缺少地址时走本地演示回显。发送前，[Webchat UI](../../../webchat/packages/webchat-ui/src/Chat.tsx#L1013)按本轮消息请求页面上下文。[注册表](../../../web/src/components/ai-page-context/registry.ts#L208)合并页面提供者与路径匹配结果，弹窗和抽屉按本轮状态重新采集。单个采集任务失败时跳过该项，合并后没有文本区块或图片则返回空值。后台轮次模式下，只有整个上下文采集调用抛错才会因采集失败中止本次发送。快照范围见[页面上下文约定](../../engineering/webchat-page-context.md)。

- **后台轮次**。[轮次入口](../../../webchat/packages/webchat-ui/src/Chat.tsx#L799)需要 `conversationRunsUrl`、渠道 ID 和会话 ID。[共享 Hook](../../../web/packages/chat-content/src/useConversationRun.ts#L97)提交命令，按 `after` 读取增量，[游标](../../../web/packages/chat-content/src/conversationRun.ts#L156)忽略已处理的事件序号。页面中断后可重新读取进度。终态和停止结果以 [OpsPilot 轮次](opspilot.md#后台轮次何时结束)为准。
- **直接流**。已有对话地址但未启用后台轮次时，[聊天组件](../../../webchat/packages/webchat-ui/src/Chat.tsx#L1119)向对话地址发起 POST，由 [Core 解析器](../../../webchat/packages/webchat-core/src/sseParser.ts#L5)处理 SSE 分块。[流生命周期](../../../webchat/packages/webchat-ui/src/streamLifecycle.ts#L56)管理读取器和取消信号，避免旧流继续更新已切换的对话。

## 可核验用例

- Web 覆盖[授权头](../../../web/src/utils/__tests__/requestAuthorization.test.ts)、[页面上下文合并](../../../web/src/components/ai-page-context/__tests__/registry.test.ts)、[宿主挂载](../../../web/src/app/%28core%29/components/global-webchat/__tests__/global-webchat.test.tsx)和[轮次恢复](../../../web/src/app/opspilot/components/custom-chat-sse/__tests__/conversationRun.test.tsx)。
- 移动端覆盖[构建地址](../../../mobile/scripts/mobile-build-config-test.mjs)、[H5 代理](../../../mobile/scripts/mobile-h5-deploy-config-test.mjs)、[H5 认证](../../../mobile/scripts/mobile-h5-auth-test.mjs)、[原生流](../../../mobile/scripts/mobile-tauri-stream-test.mjs)和[会话切换](../../../mobile/scripts/mobile-conversation-flow-test.mjs)。Webchat 单独验证[流的取消与清理](../../../webchat/tests/stream-lifecycle.issue-3556.test.mjs)及[事件合并](../../../webchat/tests/agui-event-batching.test.mjs)。
