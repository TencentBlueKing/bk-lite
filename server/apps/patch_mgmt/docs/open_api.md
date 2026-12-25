# 补丁管理开放接口

`GET /openapi/v1/patch-mgmt/module-data` 分页查询可用于数据权限规则的补丁目标。只开放 `patch_target`。指定的 `group_id` 必须在网关注入的组织集合内，超出范围返回 `TEAM_OUT_OF_SCOPE`，不自动包含下级组织。

例如 `GET /openapi/v1/patch-mgmt/module-data?module=patch_target&group_id=1&page=1&page_size=20`。页码从 1 开始，每页默认 20 条，最多 500 条。兼容参数 `child_module` 可以省略。

成功响应的 `data` 包含目标总数、页码、实际每页数量上限和按目标 ID 升序排列的记录。

```json
{"count":1,"page":1,"page_size":20,"items":[{"id":7,"name":"host-a"}]}
```
