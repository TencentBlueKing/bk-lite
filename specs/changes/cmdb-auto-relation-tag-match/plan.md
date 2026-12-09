# CMDB 自动关联按标签 key 匹配 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans。按任务顺序实现。不要提交，除非用户要求。

**Goal:** 自动关联匹配对支持「源字符串字段 = 目标 tag 指定 key 的值」，多对 AND，沿用现有对账与自动边生命周期。

**Architecture:** 在 `AutoRelationMatchPair` 上增加 `dst_tag_key`。校验允许 `str → tag`。对账取值走现有 `split_collected_tag`；含 tag key 的规则不走目标字段精确回查，改在 `TargetSnapshot` 内按取出的标量建索引。前端在目标字段为 tag 时补 key 输入。

**Tech Stack:** Django 服务端纯函数 + 现有 Graph 对账；Next.js / Ant Design 自动关联弹窗。

规格：`specs/changes/cmdb-auto-relation-tag-match/spec.md`

---

## 文件边界

| 文件 | 职责 |
|---|---|
| `server/apps/cmdb/services/auto_relation_rule.py` | 匹配对形状、key 规范化、校验、序列化 |
| `server/apps/cmdb/services/auto_relation_reconcile.py` | 从目标 tag 取值再比较；含 tag key 时关闭精确列回查 |
| `server/apps/cmdb/services/auto_relation_targets.py` | 按取出的标签值建快照索引 |
| `server/apps/cmdb/validators/field_validator.py` | 只复用 `split_collected_tag`，不改编码契约 |
| `web/src/app/cmdb/utils/autoAssociationTagMatch.ts` | 前端 key 规范化与匹配对展示文案 |
| `web/src/app/cmdb/(pages)/assetManage/management/detail/autoAssociationRules/autoAssociationRuleModal.tsx` | 允许选 tag 目标并填写 key |
| `web/src/app/cmdb/(pages)/assetManage/management/detail/autoAssociationRules/page.tsx` | 列表展示 `字段 = tag[key]` |
| `web/src/app/cmdb/types/assetManage.ts`、`web/src/app/cmdb/api/model.ts` | payload 增加 `dst_tag_key` |
| `specs/capabilities/legacy-prd-cmdb-模型管理.md` | 能力说明：tag 作目标时必须带 key |
| `server/apps/cmdb/support-files/model_config.xlsx` | 预置 `application_run_k8s_workload`（n:n、快捷筛选开） |

不改采集、不新增 OpenAPI。

---

## Task 1: 匹配对解析与校验

**Files:**
- Modify: `server/apps/cmdb/services/auto_relation_rule.py`
- Test: `server/apps/cmdb/tests/test_auto_relation_rule.py`
- Test: `server/apps/cmdb/tests/test_auto_relation_rule_validate.py`
- Test: `server/apps/cmdb/tests/bdd/auto_relation_rule.feature`

- [ ] **Step 1: 写失败测试（解析 / 去重 / 规范化）**

在 `test_auto_relation_rule.py` 增加：

```python
def test_build_match_pairs_keeps_dst_tag_key():
    pairs = ar._build_match_pairs(
        [{"src_field_id": "inst_name", "dst_field_id": "tag", "dst_tag_key": "app.kubernetes.io/name"}]
    )
    assert pairs[0].dst_tag_key == "app_kubernetes_io_name"


def test_build_match_pairs_allows_same_tag_field_different_keys():
    pairs = ar._build_match_pairs(
        [
            {"src_field_id": "inst_name", "dst_field_id": "tag", "dst_tag_key": "app"},
            {"src_field_id": "env", "dst_field_id": "tag", "dst_tag_key": "env"},
        ]
    )
    assert len(pairs) == 2


def test_build_match_pairs_dedup_includes_tag_key():
    raw = [
        {"src_field_id": "a", "dst_field_id": "tag", "dst_tag_key": "app"},
        {"src_field_id": "a", "dst_field_id": "tag", "dst_tag_key": "app"},
    ]
    assert len(ar._build_match_pairs(raw)) == 1
```

在 `test_auto_relation_rule_validate.py` 增加：

```python
_TAG_DST = [{"attr_id": "tag", "attr_type": "tag"}, {"attr_id": "name", "attr_type": "str"}]
_STR_SRC = [{"attr_id": "inst_name", "attr_type": "str"}, {"attr_id": "env", "attr_type": "str"}]


def test_validate_payload_str_to_tag_key_ok():
    payload = {
        "match_pairs": [
            {"src_field_id": "inst_name", "dst_field_id": "tag", "dst_tag_key": "app.kubernetes.io/name"}
        ]
    }
    rule = validate_auto_relation_rule_payload({}, _STR_SRC, _TAG_DST, payload)
    assert rule.match_pairs[0].dst_tag_key == "app_kubernetes_io_name"


def test_validate_payload_tag_target_requires_key():
    payload = {"match_pairs": [{"src_field_id": "inst_name", "dst_field_id": "tag"}]}
    with pytest.raises(BaseAppException):
        validate_auto_relation_rule_payload({}, _STR_SRC, _TAG_DST, payload)


def test_validate_payload_rejects_src_tag():
    src = [{"attr_id": "tag", "attr_type": "tag"}]
    payload = {"match_pairs": [{"src_field_id": "tag", "dst_field_id": "name", "dst_tag_key": "app"}]}
    with pytest.raises(BaseAppException):
        validate_auto_relation_rule_payload({}, src, _TAG_DST, payload)


def test_validate_payload_rejects_tag_key_on_str_dest():
    payload = {"match_pairs": [{"src_field_id": "inst_name", "dst_field_id": "name", "dst_tag_key": "app"}]}
    with pytest.raises(BaseAppException):
        validate_auto_relation_rule_payload({}, _STR_SRC, _TAG_DST, payload)


def test_validate_payload_rejects_contains_on_tag():
    payload = {
        "match_pairs": [
            {
                "src_field_id": "inst_name",
                "dst_field_id": "tag",
                "dst_tag_key": "app",
                "matching_rule": "contains",
            }
        ]
    }
    with pytest.raises(BaseAppException):
        validate_auto_relation_rule_payload({}, _STR_SRC, _TAG_DST, payload)


def test_dump_roundtrip_keeps_dst_tag_key():
    payload = {
        "match_pairs": [
            {"src_field_id": "inst_name", "dst_field_id": "tag", "dst_tag_key": "app"}
        ]
    }
    rule = validate_auto_relation_rule_payload({}, _STR_SRC, _TAG_DST, payload)
    dumped = parse_auto_relation_rule(dump_auto_relation_rule(rule))
    assert dumped.match_pairs[0].dst_tag_key == "app"
```

在 `auto_relation_rule.feature` 增加场景：字符串对 tag+key 通过；tag 目标缺 key 被拒；源为 tag 被拒。

- [ ] **Step 2: 跑测试，确认失败**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true \
  uv run pytest apps/cmdb/tests/test_auto_relation_rule.py apps/cmdb/tests/test_auto_relation_rule_validate.py \
  apps/cmdb/tests/bdd/test_auto_relation_rule_bdd.py --no-cov -q
```

Expected: `AutoRelationMatchPair` 没有 `dst_tag_key`，或校验仍因「类型不一致 / 不支持 tag」失败。

- [ ] **Step 3: 最小实现**

`AutoRelationMatchPair` 增加 `dst_tag_key: str = ""`。

新增：

```python
def normalize_auto_relation_tag_key(value: Any) -> str:
    key = str(value or "").strip()
    for old, new in ((".", "_"), ("/", "_"), ("-", "_")):
        key = key.replace(old, new)
    return key
```

`_build_match_pairs`：读取并规范化 `dst_tag_key`；去重键改为 `(src_field_id, dst_field_id, dst_tag_key)`。

`validate_auto_relation_rule_payload` 类型规则：

- 源类型在 `auto_relation_rule_unsupported_attr_types()` 中 → 拒绝（含 tag）。
- 目标为 `tag`：必须有规范化后非空 `dst_tag_key`；源类型必须是 `str`；`matching_rule` 只能是 `exact`。
- 目标不是 `tag`：禁止非空 `dst_tag_key`；其余保持「类型相同且目标类型受支持」。

`_serialize_rule` / compact dump / `build_auto_relation_rule_response` 在 `dst_tag_key` 非空时写出该字段。

旧 payload 无该字段时解析为空字符串，行为与现在一致。

- [ ] **Step 4: 再跑 Step 2 的命令**

Expected: PASS。顺手确认原有「类型不一致」「tag 无 key 当双方都是 tag」的旧用例：无 `dst_tag_key` 的 tag 对 tag 仍拒绝。

---

## Task 2: 从 tag 取值并比较

**Files:**
- Modify: `server/apps/cmdb/services/auto_relation_reconcile.py`
- Test: `server/apps/cmdb/tests/test_auto_relation_reconcile_svc.py`

- [ ] **Step 1: 写失败测试**

扩展 `_pair` 支持 `dst_tag_key`。新增：

```python
def test_matches_pair_tag_key_hit_and_encoded_colon():
    p = _pair("inst_name", "tag", dst_tag_key="owner")
    assert SVC._matches_pair("acme:net", ["owner:acme%3Anet", "env:prod"], p) is True
    assert SVC._matches_pair("acme:net", ["owner:other"], p) is False


def test_matches_pair_tag_key_missing_or_empty_is_false():
    p = _pair("inst_name", "tag", dst_tag_key="app")
    assert SVC._matches_pair("order-api", ["env:prod"], p) is False
    assert SVC._matches_pair("order-api", ["app:"], p) is False
    assert SVC._matches_pair("order-api", None, p) is False


def test_matches_pair_tag_key_any_duplicate_value():
    p = _pair("inst_name", "tag", dst_tag_key="app")
    assert SVC._matches_pair("order-api", ["app:other", "app:order-api"], p) is True


def test_calculate_desired_target_ids_tag_and_two_keys():
    src = {"_id": 1, "inst_name": "order-api", "env": "prod"}
    targets = [
        {"_id": 11, "tag": ["app_kubernetes_io_name:order-api", "env:prod"]},
        {"_id": 12, "tag": ["app_kubernetes_io_name:order-api", "env:test"]},
        {"_id": 13, "tag": ["app_kubernetes_io_name:payment-api", "env:prod"]},
    ]
    rules = [_rule([
        _pair("inst_name", "tag", dst_tag_key="app_kubernetes_io_name"),
        _pair("env", "tag", dst_tag_key="env"),
    ])]
    out = SVC._calculate_desired_target_ids(src, {"dst_model_id": "k8s_workload"}, rules, targets)
    assert out == {11}


def test_calculate_desired_target_ids_tag_one_to_many():
    src = {"_id": 1, "inst_name": "order-api"}
    targets = [
        {"_id": 11, "tag": ["app:order-api"]},
        {"_id": 12, "tag": ["app:order-api"]},
    ]
    rules = [_rule([_pair("inst_name", "tag", dst_tag_key="app")])]
    out = SVC._calculate_desired_target_ids(src, {"dst_model_id": "k8s_workload", "mapping": "1:n"}, rules, targets)
    assert out == {11, 12}


def test_single_exact_dest_field_none_when_tag_key():
    rules = [_rule([_pair("inst_name", "tag", dst_tag_key="app")])]
    assert SVC._single_exact_dest_field(rules) is None
```

`_calculate_desired_target_ids` 在 mapping 上不算边，只算集合；`1:n` 过滤在 `_filter_desired_targets_for_mapping`。上面 `tag_one_to_many` 断言的是 desired ids 含两个目标，不要在这一层被丢掉。

- [ ] **Step 2: 跑测试确认失败**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true \
  uv run pytest apps/cmdb/tests/test_auto_relation_reconcile_svc.py --no-cov -q
```

- [ ] **Step 3: 最小实现**

抽出：

```python
def _tag_values_for_key(tag_field, tag_key: str) -> list[str]:
    key = normalize_auto_relation_tag_key(tag_key)
    if not key:
        return []
    values = []
    for item in tag_field or []:
        parsed = split_collected_tag(str(item))
        if not parsed:
            continue
        item_key, item_value = parsed
        if normalize_auto_relation_tag_key(item_key) == key and item_value:
            values.append(item_value)
    return values
```

`_matches_pair`：若 `pair.dst_tag_key` 非空，对 `_tag_values_for_key(target_value, pair.dst_tag_key)` 任一值与 `source_value` 做原 `matching_rule` 比较（本期只有 exact）。缺 key 或空值返回 False。不要用 `None == None` 的 exact 特例。

`_single_exact_dest_field`：任一 pair 带非空 `dst_tag_key` 则返回 `None`。

- [ ] **Step 4: 再跑 Step 2 命令，Expected: PASS。** 现有 exact/iexact/contains 用例不得红。

---

## Task 3: 目标快照按标签值索引

**Files:**
- Modify: `server/apps/cmdb/services/auto_relation_targets.py`
- Test: `server/apps/cmdb/tests/test_auto_relation_reconcile_regression_service.py`

- [ ] **Step 1: 写失败测试**

```python
def test_tag_key_snapshot_indexes_extracted_value_not_whole_list():
    from apps.cmdb.services.auto_relation_rule import AutoRelationMatchPair, AutoRelationRule
    from apps.cmdb.services.auto_relation_targets import TargetSnapshot

    pair = AutoRelationMatchPair("inst_name", "tag", "exact", dst_tag_key="app")
    rule = AutoRelationRule("r", True, [pair])
    rows = [
        {"_id": 1, "tag": ["app:order-api", "env:prod"]},
        {"_id": 2, "tag": ["app:payment-api"]},
        {"_id": 3, "tag": ["env:prod"]},
    ]
    src = {"inst_name": "order-api"}
    assert SVC._calculate_desired_target_ids(src, {}, [rule], TargetSnapshot(rows)) == {1}
```

- [ ] **Step 2: 跑该文件确认新用例失败（或误把整份 list 当 unhashable 扫全表但仍碰巧对——若碰巧绿，改为断言 `candidates()` 不会把 payment 行当作索引未命中后的全表回退；至少 desired ids 只能是 `{1}`）。**

- [ ] **Step 3: 最小实现**

`TargetSnapshot.candidates`：pair 带 `dst_tag_key` 且 `matching_rule` 为 exact/iexact 时，索引 id 为 `(dst_field_id, matching_rule, dst_tag_key)`；key 用 `_tag_values_for_key` 的每个值分别入索引（重复 key 一行可进多个桶）。源值用 `source.get(src_field_id)`。不要把整个 tag list 拿去 `hash`。

无 tag key 的 pair 保持现状。

- [ ] **Step 4: 跑回归文件**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true \
  uv run pytest apps/cmdb/tests/test_auto_relation_reconcile_svc.py \
  apps/cmdb/tests/test_auto_relation_reconcile_regression_service.py --no-cov -q
```

Expected: PASS。`test_index_keeps_original_match_semantics` 仍绿。

---

## Task 4: 前端匹配对与弹窗

**Files:**
- Create: `web/src/app/cmdb/utils/autoAssociationTagMatch.ts`
- Create: `web/src/app/cmdb/utils/__tests__/autoAssociationTagMatch.test.ts`
- Modify: `web/src/app/cmdb/types/assetManage.ts`
- Modify: `web/src/app/cmdb/api/model.ts`
- Modify: `web/src/app/cmdb/(pages)/assetManage/management/detail/autoAssociationRules/autoAssociationRuleModal.tsx`
- Modify: `web/src/app/cmdb/(pages)/assetManage/management/detail/autoAssociationRules/page.tsx`
- Modify: `web/src/app/cmdb/locales/zh.json`、`web/src/app/cmdb/locales/en.json`

- [ ] **Step 1: 写失败测试**

```ts
import { describe, expect, it } from 'vitest';
import { formatAutoAssociationPairLabel, normalizeAutoRelationTagKey } from '../autoAssociationTagMatch';

describe('normalizeAutoRelationTagKey', () => {
  it('strips and replaces ksm-illegal characters', () => {
    expect(normalizeAutoRelationTagKey(' app.kubernetes.io/name ')).toBe('app_kubernetes_io_name');
  });
});

describe('formatAutoAssociationPairLabel', () => {
  it('shows tag key on the tag side', () => {
    expect(
      formatAutoAssociationPairLabel(
        { src_field_id: 'inst_name', dst_field_id: 'tag', dst_tag_key: 'app_kubernetes_io_name' },
        'src',
      ),
    ).toBe('inst_name = tag[app_kubernetes_io_name]');
  });
});
```

- [ ] **Step 2: `cd web && pnpm exec vitest run src/app/cmdb/utils/__tests__/autoAssociationTagMatch.test.ts`** Expected: 模块不存在。

- [ ] **Step 3: 实现 helper，并改弹窗**

`normalizeAutoRelationTagKey` 与后端同一套替换。`formatAutoAssociationPairLabel(pair, currentSide)`：有 `dst_tag_key` 时在目标字段后加 `[key]`；`current_side === 'dst'` 时对调显示两端，key 仍贴在 tag 字段上。

类型与 API 的 `match_pairs` 增加可选 `dst_tag_key?: string`。

弹窗：

- `unsupportedAttrTypes` 对**源**字段仍含 `tag`。
- 目标字段：在已选源里存在 `str` 时，允许 `attr_type === 'tag'`。
- 配对：`str` 源可以配 `str` 目标（现状）或 `tag` 目标。按选择顺序配对；每个 tag 目标占一个源 `str`。
- 预览每一对若目标（按关联方向映射后的 dst）为 tag，显示输入框，必填。提交前 `normalizeAutoRelationTagKey`，空 key 阻断保存。
- `handleOk` 写出 `dst_tag_key`。从 workload 侧打开（`current_side === 'dst'`）时仍先对调字段，再把 key 写到 **关联定义的 dst**（tag 所在侧）。

列表 `page.tsx` 用 `formatAutoAssociationPairLabel` 展示。

提示文案（`autoAssociationRuleTip`）补一句：目标为标签时填写 key，多条件同时满足；应用挂工作负载请使用预置的 `application_run_k8s_workload`（n:n），不要改成 1:1 或 1:n。

- [ ] **Step 4: 再跑 vitest；另跑现有自动关联相关页面不会因类型报错。**

```bash
cd web && pnpm exec vitest run src/app/cmdb/utils/__tests__/autoAssociationTagMatch.test.ts
```

Expected: PASS。

---

## Task 5: 能力说明与回归

**Files:**
- Modify: `specs/capabilities/legacy-prd-cmdb-模型管理.md` §3.6
- Modify: `docs/design/product-decisions/cmdb-auto-relation-tag-match.md`（若尚无则创建）

- [ ] **Step 1: 改能力说明**

把「枚举、标签、表格、组织、用户类型字段不参与匹配」改为：

- 源字段：枚举、标签、表格、组织、用户不参与。
- 目标字段：标签仅在匹配对提供 `dst_tag_key` 时参与，比较该 key 的值；枚举、表格、组织、用户仍不参与。
- 多匹配对全部成立才命中。

- [ ] **Step 2: 全量相关回归**

```bash
cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true \
  uv run pytest apps/cmdb/tests/test_auto_relation_rule.py \
  apps/cmdb/tests/test_auto_relation_rule_validate.py \
  apps/cmdb/tests/bdd/test_auto_relation_rule_bdd.py \
  apps/cmdb/tests/test_auto_relation_reconcile_svc.py \
  apps/cmdb/tests/test_auto_relation_reconcile_regression_service.py \
  apps/cmdb/tests/test_auto_relation_pending.py --no-cov
```

Expected: PASS。

---

## Spec 覆盖

| 规格条目 | 任务 |
|---|---|
| str 字段对 tag key | Task 1–2 |
| 多匹配对 AND | Task 2 |
| 1:n 多工作负载 | Task 2（desired ids）；映射过滤沿用现逻辑 |
| 缺 key / 空值不命中 | Task 2 |
| `.` `/` `-` 规范化 | Task 1、4 |
| 异步对账/自动边不改协议 | 无新任务，沿用 pending |
| 手工边不删 | 无新任务，边来源标记不变 |
| 列表显示 key | Task 4 |
| 不做方案 B / Pod / 预置自动规则 | 未列入任务 |

## 不做

- 不预置自动关联规则和推荐标签 key 名单。关系种子预置 `application_run_k8s_workload`（n:n）。
- 不提交 git，除非用户明确要求。
