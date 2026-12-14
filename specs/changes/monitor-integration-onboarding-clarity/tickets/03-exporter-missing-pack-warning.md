# 03 — Exporter 接入页缺包 Warning

GitHub: https://github.com/TencentBlueKing/bk-lite/issues/7396

Status: done

Blocked by: 02 — NATS 查询采集器是否已导入包

**What to build:** Exporter 接入页顶部 Warning：节点管理没有对应已导入包（或无法确认）时提示去上传。有节点管理菜单则新开采集器页。保存不拦截。

- [ ] 仅 `collect_type=exporter` 展示；用插件 `collector` 名称查询
- [ ] 未导入包与 RPC 失败都能看到 Warning，文案可区分
- [ ] 「去节点管理上传」在有菜单权限时新开 `/node-manager/collector`，无权限不渲染链接
- [ ] 缺包时仍可保存接入
