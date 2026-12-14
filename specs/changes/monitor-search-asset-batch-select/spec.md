# 搜索页资产筛选保留条件并支持批量选择

Status: implemented

对应需求 p398_1167。

## Problem Statement

监控搜索页的资产是多选下拉。录入应用名筛出一批 Pod 后，点中第一个，筛选词被清掉，下一个还要重新录入。K8s 下一个应用有很多 Pod，下拉里连续点选不够用。

## Solution

两处一起做。下拉选中后保留筛选词，便于连续点选。另给一个弹框表格，筛选词在勾选过程中保持不变，确认后把勾选结果写回该查询组的 `instanceIds`。

## User Stories

1. As a 搜索用户, I want 在资产下拉里选中一项后筛选词还在, so that 我可以继续点同一个应用下的下一个 Pod。
2. As a 搜索用户, I want 打开弹框后按应用名筛选并勾选多个 Pod，筛选词不丢, so that 一次确认就能选中这一批。
3. As a 搜索用户, I want 弹框打开时看到已经选中的资产, so that 我可以追加或取消，而不是从零再选。

## Implementation Decisions

- 页面是 `web/src/app/monitor/(pages)/search/queryPanel.tsx` 的资产多选。每个查询组各自一份选择，不串组。
- 现有下拉设置 `autoClearSearchValue={false}`。筛选规则继续用 `matchInstanceSelectOption`。
- 资产字段旁增加「批量选择」。弹框用现有 `OperateModal` 和 `CustomTable`，布局用 Tailwind。不新建 SCSS Module，不硬编码主题色。
- 弹框数据用该组已经加载的实例，不新增接口，也不再请求 `page_size: -1`。未选对象或插件时按钮不可用，与下拉禁用条件一致。
- 弹框筛选词由弹框自己的输入框持有，勾选、翻页、关闭行都不清空它。匹配范围是 `matchInstanceSelectOption` 已覆盖的展示名、悬停全文、实例 id，并加上 `instance_id_values` 的每一段，这样应用名在身份路径中间时也能命中。
- 打开弹框时勾选等于该组当前 `instanceIds`。确认后用勾选结果替换该组的 `instanceIds`。取消不改。
- 不复用策略页 `selectAssets.tsx`。那个弹框写的是策略 source，还带组织树，和搜索页的实例 id 不是同一份数据。

## Testing Decisions

- 纯函数测试：筛选词命中应用名（身份路径中的一段）、Pod 名和实例 id；不命中无关词。
- 组件测试：下拉多选不会在选择后清掉筛选；打开弹框带入已选 id；确认写回 `instanceIds`，取消不写回。先前同类测试是 `queryPanel.identity.test.tsx`。
- 只跑搜索页相关的前端测试。不要求浏览器点击。

## Out of Scope

- 策略页的监控目标选择。
- 服务端分页或新的实例查询参数。
- 按组织树选择资产。

## 验证

`cd web && pnpm exec vitest run 'src/app/monitor/(pages)/search'`：7 files，36 passed。覆盖应用名/Pod 名/实例 id 筛选、下拉选中后保留筛选词、弹框带入已选、确认替换、取消不改、翻页和取消勾选不清筛选词、查询组互不写回。`pnpm exec tsx scripts/monitor-search-plugin-scope-test.ts` 通过。
