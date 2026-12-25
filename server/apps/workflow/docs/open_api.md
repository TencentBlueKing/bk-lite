# 编排中心开放接口

供第三方（如 ITSM）选择并异步执行已发布流程。团队由 API 令牌绑定，请求体不得自报 `team`。

| 接口 | 方法 | 说明 |
|------|------|------|
| `/openapi/v1/workflow/workflows` | POST | 分页列出当前组织已发布且启用的流程（不含画布定义） |
| `/openapi/v1/workflow/execute-async` | POST | 按 `workflow_id` 启动流程；完成后经网关回调 |
| `/openapi/v1/workflow/trigger` | POST | 使用已启用的 Webhook 触发器启动流程 |
| `/openapi/v1/workflow/webhook-test` | POST | 向本组织的临时监听会话发送测试事件 |

## 列表

请求：`{ "name": "", "page": 1, "page_size": 20 }`

响应 `data`：

```json
{ "count": 1, "page": 1, "page_size": 20, "items": [{ "id": "12", "name": "巡检", "description": "", "current_version": 1, "enabled": true }] }
```

页码从 1 开始，每页默认 20 条，最多 100 条。`id` 为字符串。ITSM 下拉的 `output_template.arr` 必须写 `data.items`（网关信封是 `{result, data}`）。

## 异步执行

请求：

```json
{
  "workflow_id": "12",
  "inputs": {},
  "callback_context": {
    "callback_url": "https://.../action_components/callback/",
    "callback_token": "...",
    "operator": "system",
    "timeout": 3600
  }
}
```

`callback_context` 由网关在 `is_callback=true` 时注入。响应 `{ "accepted": true, "execution_id": "<uuid>" }`。

流程进入终态后写入独立 outbox 再 HTTP 回调。回调失败只更新 outbox，不回写编排执行状态。含运行时主机目标字段的流程暂不支持该入口。

回调 URL 回写缺省值与作业平台相同：Docker Compose 走 `https://traefik`。网关按外部服务 `callback_paths` 放行，不另配 Callback Secret。见作业平台 `docs/open_api.md`。


## 触发与重试

执行、触发和临时测试均要求 `workflow-Execute`。启动流程还会检查实例操作权限。同一流程、身份和组织重试异步执行时复用 `callback_token`，返回原 `execution_id`。不同执行必须使用不同令牌。

`trigger` 接受触发器 UUID `trigger_id`、必填的 `idempotency_key` 和可选输入对象 `inputs`。重试时原样提交同一事件和幂等键。返回 `execution_id`、`created`、`status`。立即返回模式的状态为 `ACCEPTED`，等待模式成功时为 `SUCCEEDED`，并附带流程配置的 `response`。

`webhook-test` 接受临时会话 `token` 和可选事件对象 `body`，捕获成功返回 `{"captured":true}`。临时令牌不得写入日志。
