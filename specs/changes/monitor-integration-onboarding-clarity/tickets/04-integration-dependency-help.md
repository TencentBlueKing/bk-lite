# 04 — 集成页采集依赖说明

GitHub: https://github.com/TencentBlueKing/bk-lite/issues/7397

Status: done

Blocked by: None

**What to build:** 集成列表搜索条右侧、新建按钮左侧放问号。点击打开侧栏，按 Telegraf / Exporter / StarGazer / 自建说明依赖，不枚举全部插件。

- [ ] 问号在 `SearchActionBar` 的 actions 中，位于新建左侧
- [ ] 侧栏四段依赖说明与原型一致：Telegraf 一般已有组件；Exporter 需先上传包；StarGazer 是无 Agent 远程采；自建四种类型含义
- [ ] 不替代单插件接入指南
