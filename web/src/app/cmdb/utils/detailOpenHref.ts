/**
 * CMDB 详情壳左侧简介只读 query：model_name、icn、inst_name，没有 inst_name 时用 ip_addr。
 * 与资产列表进详情的参数对齐，落地页不再把已知名称显示成 --。
 */
export type CmdbDetailOpenPage = 'baseInfo' | 'changeRecords';

export interface CmdbDetailOpenFields {
  modelId?: string;
  instName?: string;
  ipAddr?: string;
  modelName?: string;
  icn?: string;
}

export interface CmdbModelCatalogItem {
  model_id?: string;
  model_name?: string;
  icn?: string;
}

const text = (value: unknown): string => {
  if (typeof value === 'string') return value.trim();
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return '';
};

export function readCmdbInstanceOpenFields(
  detail: Record<string, unknown> | null | undefined,
): CmdbDetailOpenFields {
  const record = detail || {};
  return {
    modelId: text(record.model_id),
    instName: text(record.inst_name) || text(record.name),
    ipAddr: text(record.ip_addr),
    modelName: text(record.model_name),
    icn: text(record.icn) || text(record.icon),
  };
}

/** 只补空字段，已有实例名或模型名不被目录覆盖。 */
export function mergeCmdbOpenFields(
  ...parts: Array<CmdbDetailOpenFields | null | undefined>
): CmdbDetailOpenFields {
  const merged: CmdbDetailOpenFields = {};
  const keys = ['modelId', 'instName', 'ipAddr', 'modelName', 'icn'] as const;
  for (const part of parts) {
    if (!part) continue;
    for (const key of keys) {
      if (!merged[key] && part[key]) merged[key] = part[key];
    }
  }
  return merged;
}

export function modelOpenFieldsFromCatalog(
  modelList: CmdbModelCatalogItem[] | null | undefined,
  modelId: string,
): CmdbDetailOpenFields {
  const id = modelId.trim();
  if (!id) return {};
  const model = (modelList || []).find((item) => item.model_id === id);
  if (!model) return {};
  return {
    modelId: id,
    modelName: text(model.model_name),
    icn: text(model.icn),
  };
}

export function buildCmdbDetailOpenHref(
  page: CmdbDetailOpenPage,
  instUuid: string,
  fields: CmdbDetailOpenFields,
): string {
  const uuid = instUuid.trim();
  if (!uuid) return '';
  const params = new URLSearchParams();
  if (fields.icn) params.set('icn', fields.icn);
  if (fields.modelName) params.set('model_name', fields.modelName);
  if (fields.modelId) params.set('model_id', fields.modelId);
  params.set('inst_uuid', uuid);
  if (fields.instName) params.set('inst_name', fields.instName);
  else if (fields.ipAddr) params.set('ip_addr', fields.ipAddr);
  return `/cmdb/assetData/detail/${page}?${params.toString()}`;
}
