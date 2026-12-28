import type { AssetListItem } from '@/app/cmdb/types/assetSearch';
import type { AttrFieldType, UserItem } from '@/app/cmdb/types/assetManage';
import { getFieldItem } from '@/app/cmdb/utils/common';
import { normalizeTagValues } from '@/app/cmdb/utils/tag';

export function buildResultRows(
  data: AssetListItem[],
  properties: AttrFieldType[],
  userList: UserItem[],
  searchText: string
) {
  const byId = new Map<string, AttrFieldType>();
  for (const field of properties) {
    // 重名字段沿用第一条定义，包括没有展示名的字段。
    if (!byId.has(field.attr_id)) byId.set(field.attr_id, field);
  }

  return data.map((instance) => {
    const fields = Object.entries(instance).flatMap(([key, raw]) => {
      const fieldItem = byId.get(key);
      if (!fieldItem?.attr_name) return [];
      const value: string = getFieldItem({
        fieldItem,
        userList,
        isEdit: false,
        value: raw,
        hideUserAvatar: true,
      }) || '--';
      const tags = fieldItem.attr_type === 'tag' ? normalizeTagValues(raw) : undefined;
      const highlighted = typeof value === 'string' && value.includes(searchText);
      const visible = key === 'inst_name' || key === 'organization' ||
        highlighted || (tags?.some((tag) => tag.includes(searchText)) ?? false);
      return [{ key, label: fieldItem.attr_name, value, tags, highlighted, visible }];
    });

    return {
      inst_uuid: instance.inst_uuid,
      inst_name: fields.some(({ key }) => key === 'inst_name') ? instance.inst_name : undefined,
      fields,
    };
  });
}
