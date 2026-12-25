import type { MetricItem } from '@/app/monitor/types';
import { HIDDEN_PLATFORM_TAG_KEYS, isSelfMetricName } from '../configure/scriptMetricsParser';

// 行内编辑按大小写不敏感的目录规则保留平台维度，展示层仍按原始键过滤。
const isPreservedMetricDimensionName = (name: string): boolean => {
  const lower = name.toLowerCase();
  return HIDDEN_PLATFORM_TAG_KEYS.has(lower) || lower.startsWith('bklite_script_');
};

export interface MetricInlineDraft {
  display_name: string;
  metric_group: number;
  unit: string;
  data_type: string;
  description: string;
  dimensions: string[];
}

export interface MetricInlineItemError {
  id: number;
  name: string;
  field?: string | null;
  message: string;
  code?: string;
}

type MetricBatchUpdateItem = { id: number } & Partial<MetricInlineDraft>;

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;

export const isMetricInlineReadonly = (
  metric: { is_pre?: unknown; name?: unknown },
  isScriptPlugin: boolean
): boolean => {
  if (metric.is_pre === true) return true;
  const name = String(metric.name || '');
  if (isScriptPlugin) return isSelfMetricName(name);
  const lower = name.toLowerCase();
  return lower.startsWith('bklite_script_') || lower.startsWith('bklite_script.');
};

export const catalogEditableDimensionNames = (
  dims?: Array<{ name?: string }> | null,
  isScriptPlugin = false
): string[] =>
  (dims || [])
    .map((item) => String(item?.name || '').trim())
    .filter((name) => name && !(isScriptPlugin && isPreservedMetricDimensionName(name)));

export const normalizeInlineDimensionNames = (names: string[] | undefined): string[] =>
  (names || []).map((name) => String(name || '').trim()).filter(Boolean);

export const findInlineDimensionIssue = (
  names: string[] | undefined,
  isScriptPlugin = false
): { code: 'reserved' | 'duplicate'; name: string } | null => {
  const seen = new Set<string>();
  for (const name of normalizeInlineDimensionNames(names)) {
    const lower = name.toLowerCase();
    if (isScriptPlugin && isPreservedMetricDimensionName(name)) {
      return { code: 'reserved', name };
    }
    if (seen.has(lower)) {
      return { code: 'duplicate', name };
    }
    seen.add(lower);
  }
  return null;
};

const sameDimensionNames = (left: string[], right: string[]): boolean =>
  left.length === right.length && left.every((name, index) => name === right[index]);

export const snapshotMetricInlineDraft = (
  metric: MetricItem,
  isScriptPlugin = false
): MetricInlineDraft => {
  const dataType =
    String(metric.data_type || 'Number') === 'Enum' ? 'Enum' : 'Number';
  return {
    display_name: String(metric.display_name || metric.name || '').trim(),
    metric_group: Number(metric.metric_group) || 0,
    unit: String(metric.unit || ''),
    data_type: dataType,
    description: String(
      (typeof metric.description === 'string' ? metric.description : '') ||
        metric.display_description ||
        ''
    ),
    dimensions: catalogEditableDimensionNames(
      metric.dimensions,
      isScriptPlugin
    )
  };
};

export const normalizeMetricInlineDraft = (
  draft: MetricInlineDraft
): MetricInlineDraft => ({
  display_name: String(draft.display_name || '').trim(),
  metric_group: Number(draft.metric_group) || 0,
  unit: String(draft.unit || ''),
  data_type: draft.data_type === 'Enum' ? 'Enum' : 'Number',
  description: draft.description == null ? '' : String(draft.description),
  dimensions: normalizeInlineDimensionNames(draft.dimensions)
});

// 高亮和计数使用原始差异。请求中枚举不带单位，切回数字时必须带上单位。
export const collectInlineChanges = (
  drafts: Record<number, MetricInlineDraft>,
  baseline: Record<number, MetricInlineDraft>,
  readonlyIds: Set<number>
) => {
  const dirty: Record<number, Partial<MetricInlineDraft>> = {};
  const items: MetricBatchUpdateItem[] = [];
  let count = 0;
  for (const key of Object.keys(drafts)) {
    const id = Number(key);
    if (!drafts[id] || !baseline[id] || drafts[id] === baseline[id]) continue;

    const next = normalizeMetricInlineDraft(drafts[id]);
    const prev = normalizeMetricInlineDraft(baseline[id]);
    const changes: Partial<MetricInlineDraft> = {};
    if (next.display_name !== prev.display_name) changes.display_name = next.display_name;
    if (next.metric_group !== prev.metric_group) changes.metric_group = next.metric_group;
    if (next.data_type !== prev.data_type) changes.data_type = next.data_type;
    if (next.unit !== prev.unit && (next.data_type !== 'Enum' || prev.data_type !== 'Enum')) {
      changes.unit = next.unit;
    }
    if (next.description !== prev.description) changes.description = next.description;
    if (!sameDimensionNames(next.dimensions, prev.dimensions)) {
      changes.dimensions = next.dimensions;
    }

    const changed = Object.keys(changes).length;
    if (!changed) continue;
    dirty[id] = changes;
    if (readonlyIds.has(id)) continue;
    count += changed;
    if (!Number.isFinite(id) || id <= 0) continue;
    const { description, dimensions, ...fields } = changes;
    const item: MetricBatchUpdateItem = { id, ...fields };
    if (next.data_type === 'Enum') {
      delete item.unit;
    } else if (changes.unit !== undefined || prev.data_type === 'Enum') {
      item.unit = next.unit || 'none';
    }
    if (description !== undefined) item.description = description;
    if (dimensions !== undefined) item.dimensions = dimensions;
    items.push(item);
  }
  return { dirty, count, items };
};

export const applySuccessfulItemsToBaseline = (
  baseline: Record<number, MetricInlineDraft>,
  drafts: Record<number, MetricInlineDraft>,
  ids: number[]
): Record<number, MetricInlineDraft> => {
  const next = { ...baseline };
  ids.forEach((id) => {
    if (drafts[id]) {
      next[id] = normalizeMetricInlineDraft(drafts[id]);
    }
  });
  return next;
};

const parseErrorEntry = (value: unknown): MetricInlineItemError | null => {
  const record = asRecord(value);
  if (!record) {
    return null;
  }
  const id = Number(record.id);
  if (!Number.isFinite(id) || id <= 0) {
    return null;
  }
  const message = String(record.message || record.detail || '').trim();
  if (!message) {
    return null;
  }
  return {
    id,
    name: String(record.name || ''),
    field:
      record.field == null || record.field === ''
        ? null
        : String(record.field),
    message,
    code: record.code == null ? undefined : String(record.code)
  };
};

export const parseMetricBatchUpdateErrors = (
  error: unknown
): MetricInlineItemError[] => {
  const record = asRecord(error);
  const payload = asRecord(record?.payload) || asRecord(asRecord(record?.response)?.data) || record;
  const list = Array.isArray(payload?.errors)
    ? payload.errors
    : asRecord(payload?.data)?.errors;
  if (!Array.isArray(list)) {
    return [];
  }
  return list
    .map((item) => parseErrorEntry(item))
    .filter((item): item is MetricInlineItemError => Boolean(item));
};

export const fieldErrorMessage = (
  errors: MetricInlineItemError[] | undefined,
  field: keyof MetricInlineDraft
): string => {
  if (!errors?.length) {
    return '';
  }
  const matched = errors.find((item) => item.field === field);
  if (matched) {
    return matched.message;
  }
  if (field === 'display_name') {
    const rowLevel = errors.find((item) => !item.field);
    return rowLevel?.message || '';
  }
  return '';
};
