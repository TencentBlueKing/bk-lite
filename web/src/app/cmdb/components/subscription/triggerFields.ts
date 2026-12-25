import type { AttrFieldType } from '@/app/cmdb/types/assetManage';
import type { RelationChangeConfig } from '@/app/cmdb/types/subscription';

const excludedFields = new Set([
  'inst_name',
  'organization',
  'collect_task',
  'update_time',
  'updated_time',
  'is_collect_task',
]);

export function defaultWatchFields(ids: string[]) {
  return ids.filter((id) => !excludedFields.has(id));
}

export function modelAttributes(data: { groups?: Array<{ attrs?: AttrFieldType[] }> }): AttrFieldType[] {
  if (!Array.isArray(data?.groups)) return [];
  return data.groups.flatMap((group) => Array.isArray(group?.attrs) ? group.attrs : []);
}

type RelatedModels = NonNullable<RelationChangeConfig['related_models']>;

export function readRelatedModels(config?: RelationChangeConfig): RelatedModels {
  const models = config?.related_models;
  if (Array.isArray(models) && models.length) {
    return models.filter((model) => !!model?.related_model).map(({ related_model, fields }) => ({
      related_model,
      fields: Array.isArray(fields) ? fields : [],
    }));
  }
  if (!config?.related_model) return [];
  return [{ related_model: config.related_model, fields: Array.isArray(config.fields) ? config.fields : [] }];
}

// 旧规则仍读取首个模型的单值字段。
export function writeRelatedModels(models: RelatedModels): RelationChangeConfig {
  return {
    related_models: models,
    related_model: models[0]?.related_model,
    fields: models[0]?.fields || [],
  };
}
