# 客户端与嵌入式对话

[Web 根布局](../../../web/src/app/layout.tsx)承载控制台。各业务模块在 [App Router](../../../web/src/app/) 下维护页面、接口和交互。请求公共逻辑见 [request.ts](../../../web/src/utils/request.ts)，页面状态和组件选型见 [Web 设计](../../../web/DESIGN.md)。

[移动端布局](../../../mobile/src/app/layout.tsx)与 [应用 Provider](../../../mobile/src/app/app-providers.tsx)独立装配。移动端维护自己的[导航状态](../../../mobile/src/navigation/)和 [Tauri 宿主](../../../mobile/src-tauri/)，不能从 Web 路由推断移动端具备同一入口。

[Webchat Core](../../../webchat/packages/webchat-core/src/)处理会话、SSE 和状态转换。[UI 包](../../../webchat/packages/webchat-ui/src/)提供展示与宿主集成。接入当前页面上下文时按[对接规范](../../engineering/webchat-page-context.md)核对每轮的快照边界。
