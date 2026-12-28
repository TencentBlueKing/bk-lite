import type { FormInstance } from 'antd/es/form';
import { findSnmpInterfaceFilter, SNMP_INTERFACE_FILTERS } from './snmpInterfaceFilterMode';

const previousValuesByForm = new WeakMap<FormInstance, Record<string, unknown>>();

export const normalizeMutexValues = (value: unknown): string[] => {
  if (value == null || value === '') return [];
  if (Array.isArray(value)) {
    return value.map((item) => String(item).trim()).filter(Boolean);
  }
  return String(value)
    .split(/[,，]/)
    .map((item) => item.trim())
    .filter(Boolean);
};

/**
 * 解析单条 ifType：仅接受纯数字，或「数字 - 名称」展示格式（取数字）。
 * 「111-asdf」这类非法输入返回 null。
 */
export const parseIfTypeTag = (raw: unknown): string | null => {
  const text = String(raw ?? '').trim();
  if (!text) return null;
  if (/^\d+$/.test(text)) return text;
  const labeled = text.match(/^(\d+)\s+-\s+.+$/);
  return labeled ? labeled[1] : null;
};

/** 规范化 ifType 多选/tags 值；rejected 为无法识别的原始输入 */
export const normalizeIfTypeTags = (
  value: unknown
): { values: string[]; rejected: string[] } => {
  const list = Array.isArray(value)
    ? value
    : value == null || value === ''
      ? []
      : [value];
  const values: string[] = [];
  const rejected: string[] = [];
  const seen = new Set<string>();
  for (const item of list) {
    const raw = String(item ?? '').trim();
    if (!raw) continue;
    const parsed = parseIfTypeTag(raw);
    if (!parsed) {
      rejected.push(raw);
      continue;
    }
    if (!seen.has(parsed)) {
      seen.add(parsed);
      values.push(parsed);
    }
  }
  return { values, rejected };
};

/**
 * 两侧都有值时，把“后变为非空”的一侧记为后填写侧；冲突解除时清空标记。
 * 先填写的一侧不提示，仅后填写侧右侧红字提示。
 */
export const trackSnmpFilterMutexLastChanged = (
  changedValues: Record<string, unknown>,
  allValues: Record<string, unknown>,
  form: FormInstance
) => {
  const touched = new Set(Object.keys(changedValues || {}).map(findSnmpInterfaceFilter));
  const prev = previousValuesByForm.get(form) || {};
  const patch: Record<string, unknown> = {};

  for (const filter of touched) {
    if (!filter) continue;
    const { lastKey, exclude, include } = filter;
    const fields = [exclude, include];
    if (!fields.every((name) => normalizeMutexValues(allValues?.[name]).length)) {
      patch[lastKey] = undefined;
      continue;
    }
    const wasOccupied = (name: string) => normalizeMutexValues(prev[name]).length > 0;
    if (fields.every(wasOccupied)) continue;
    // 同时修改两侧时，优先标注刚从空值变成非空的一侧，其次按排除、包含排序。
    const changed = fields.filter((name) => name in changedValues);
    patch[lastKey] = changed.find((name) => !wasOccupied(name)) || changed[0];
  }

  if (Object.keys(patch).length) {
    form.setFieldsValue(patch);
  }

  previousValuesByForm.set(form, { ...(allValues || {}) });
};

/** 保存拦截用：返回所有同维黑白名单冲突 */
export const getSnmpFilterMutexConflicts = (
  values: Record<string, unknown>,
  t: (id: string, defaultMessage?: string, values?: Record<string, string>) => string
): string[] => {
  return SNMP_INTERFACE_FILTERS
    .filter(({ exclude, include }) =>
      normalizeMutexValues(values[exclude]).length && normalizeMutexValues(values[include]).length
    )
    .map(({ exclude, include }) =>
      t('monitor.integrations.filterMutexConflict', '', {
        left: t(`monitor.integrations.filterMutexFields.${exclude}`),
        right: t(`monitor.integrations.filterMutexFields.${include}`)
      })
    );
};
