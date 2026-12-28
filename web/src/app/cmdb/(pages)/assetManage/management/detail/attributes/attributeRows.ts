import type { AttrGroup, AttrItem, FullInfoUniqueRuleItem, UniqueDisplayType } from '@/app/cmdb/types/assetManage';

export function attributeRows(
  groups: Array<Pick<AttrGroup, 'id'> & { attrs?: AttrItem[] }>,
  rules: Pick<FullInfoUniqueRuleItem, 'field_ids'>[],
): AttrItem[] {
  const uniqueness = new Map<string, UniqueDisplayType>();
  for (const { field_ids: ids } of rules) {
    // 同一属性可以同时属于单字段和联合唯一规则，联合唯一优先。
    for (const id of ids) {
      if (ids.length > 1) uniqueness.set(id, 'joint');
      else if (!uniqueness.has(id)) uniqueness.set(id, 'single');
    }
  }

  return groups.flatMap((group) => (group.attrs || []).map((attr) => ({
    ...attr,
    group_id: String(group.id),
    unique_display_type: uniqueness.get(attr.attr_id) ?? (attr.is_only ? 'single' : 'none'),
  })));
}

export function groupAttributes(groups: Pick<AttrGroup, 'id'>[], rows: AttrItem[], filter: string) {
  const grouped: Record<string, AttrItem[]> = {};
  for (const group of groups) grouped[String(group.id)] = [];

  const keyword = filter.toLowerCase();
  for (const attr of rows) {
    if (keyword && !attr.attr_id?.toLowerCase().includes(keyword) &&
        !attr.attr_name?.toLowerCase().includes(keyword)) continue;
    if (attr.group_id) grouped[attr.group_id]?.push(attr);
  }
  return grouped;
}
