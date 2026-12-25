# CMDB 实例按条件授权

Status: in-progress

## Problem Statement

组织管理员给 CMDB 资产实例授权时，只能选「全部」或逐条点名。一批实例共有同一属性（例如操作系统为 Linux）时，无法写成一条规则。点名列表也不会随后来新增的实例自动扩大。

## Solution

只在 CMDB 的实例资源类型上增加第三种授权范围：按属性条件。规则里保存 FilterItem 形式的 `query_list`，不保存当时命中的实例 UUID。查询和单实例鉴权时按当前属性求值。后来满足条件的实例进入该授权，不再满足的实例离开该授权。点名授权不因条件未命中而删除。同一实例命中多条授权时取并集，Operate 高于 View。管理员可预览当前命中实例，预览结果不写回规则。

## User Stories

1. As a 组织管理员, I want to grant View or Operate on CMDB instances that match attribute filters of the current model, so that I do not maintain a static UUID list.
2. As a 组织管理员, I want later instances that start matching the saved filters to receive that grant automatically, so that new assets in the same class are covered.
3. As a 组织管理员, I want named instance grants to remain after an instance stops matching a condition grant, so that an explicit grant is not silently dropped.
4. As a 组织管理员, I want Operate to win when a named grant and a condition grant both hit the same instance, so that the higher permission is what the user gets.
5. As a 组织管理员, I want to preview currently matching instances with pagination before saving, so that I can check the condition without writing hits into the rule.
6. As an operator of monitor, job, log, node or patch grants, I want the grant dialog to stay all/named only, so that other apps do not gain a condition scope.

## Implementation Decisions

- Persist condition rows in the existing `GroupDataRule.rules` JSON list. Do not add a table or expand hits into UUID snapshots.
- Named data shape for one leaf rule list:

  - all: `id` is `0`
  - none: `id` is `-1`
  - named: `id` is `inst_uuid`
  - condition:

    ```json
    {
      "id": "condition:<stable-id>",
      "name": "按条件",
      "permission": ["View"],
      "scope": "condition",
      "query_list": [{"field": "os_type", "type": "str=", "value": "Linux"}]
    }
    ```

- `query_list` uses CMDB FilterItem: `field`, `type`, `value`, optional `start`/`end`. Multiple items AND. At least one valid item. Empty conditions are not saved.
- Frontend `PermissionRuleItem` and `PermissionConfig` round-trip condition rows. `convertApiDataToFormData` must not treat `condition:` ids as named instances. `ResourceGrant.scope` is `all | specific | condition`.
- NATS `get_user_rules_by_app` keeps `{instance, team}` for every app. Condition rows go to a sibling `condition` list. Other apps ignore that key. Condition rows must not appear in `instance`.
- Permission cache stores the rule JSON, including `query_list`, never the then-matching UUID set.
- CMDB list filter: a condition group is AND inside and OR with named `inst_uuid` filters. Do not flatten AND items into the existing OR list. Graph `format_search_params` accepts a nested `type=group` item for that OR slot. Org-wide access (`team_permission`, or the historical empty-`inst_names` all-grant with no restricting conditions) keeps the list unrestricted; a sibling condition row may raise object permission but must not hide instances. Condition-only grants must not fall through to an org-wide fulltext branch. Restricted lists (named and/or condition) keep the creator OR.
- Single-instance auth (`has_object_permission`, `add_instance_permission`) evaluates current instance attributes against each condition `query_list`, then unions with org-all and named UUID grants.
- `delete_rules` still removes named ids only. Condition rows stay.
- Grant UI shows 按条件 only when app is `cmdb` and module is `instances`. Operators match asset-list attribute filters on that model's own attributes. Load attrs from CMDB. Do not reuse the asset-list FilterBar zustand store.
- Hit preview uses org plus `query_list` lookup and does not write matches into the rule.
- No compatibility layer for hypothetical future apps.

## Testing Decisions

Tests assert observable load, filter, auth, save/echo, and UI visibility, not private helper names.

- Rule load: condition rows land in `condition`, not `instance`. Non-CMDB apps still see only `{instance, team}` semantics for named rows.
- List filter: named UUID OR a condition group. AND inside the group is not flattened into the OR list. All-grant plus a condition sibling leaves `_build_format_permission_dict` empty for that org. Condition-only fulltext params keep an org AND (group OR creator) branch.
- Single-instance auth: matching attributes grant access. Named grant remains when the condition misses. Union takes Operate over View. All-grant View plus condition Operate still Views non-matching instances.
- Frontend: condition save/echo. Non-CMDB dialogs hide condition scope. Preview requests include `query_list` and do not persist items.

Prior art: `server/apps/system_mgmt/tests/test_data_permission_grants.py`, `server/apps/cmdb/tests/test_permission_util.py`, `web/src/app/system-manager/utils/__tests__/grantEditor.test.ts`, `web/src/app/system-manager/components/application/permission/__tests__/grantDialog.test.tsx`.

## Out of Scope

Advanced-filter relation paths. AND/OR toggle. Condition grants for monitor, job, log, node, patch. Expanding conditions into saved instance snapshots.

## Acceptance

- A CMDB instance leaf can store one condition grant alongside all/named rows.
- Matching is evaluated at query time from stored `query_list`.
- Named grants survive a condition miss. Higher permission wins on overlap.
- Other apps stay all/named.
- Admin can page through current hits without mutating the rule.
