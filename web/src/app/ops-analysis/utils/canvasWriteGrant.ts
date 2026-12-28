/**
 * 页面只核对授权快照，不重新理解用户原话。
 * 合并和筛选同步之后，未授权且非派生的字段恢复为修改前的值。
 */

import type { CanvasFieldDiff } from './canvasWriteDiff';

export interface CanvasWriteGrant {
  grants: Array<{ target: string; fields: string[]; create?: boolean; delete?: boolean }>;
  exclude: string[];
  keep?: string[];
  values: Record<string, Record<string, unknown>>;
  requirements?: Array<{ id: string; text: string }>;
}

const DERIVED_FIELDS = new Set(['filters', 'filterValues']);
const LAYOUT_FIELDS = ['x', 'y', 'w', 'h'] as const;

const isGroupNode = (node?: Record<string, unknown>) => node?.itemType === 'group';

const grantAllowsWidgetCreate = (grant: CanvasWriteGrant) => (
  grant.grants.some((item) => item.create === true && item.target === '*')
);

const isRecord = (value: unknown): value is Record<string, unknown> => (
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)
);

const ident = (item: Record<string, unknown>) => {
  const value = item.i ?? item.id;
  return typeof value === 'string' && value ? value : '';
};

export const readCanvasWriteGrant = (value: unknown): CanvasWriteGrant | null => {
  if (!isRecord(value) || !Array.isArray(value.grants)) return null;
  const grants = value.grants.flatMap((item) => {
    if (!isRecord(item) || typeof item.target !== 'string' || !item.target) return [];
    const fields = Array.isArray(item.fields) ? item.fields.filter((field): field is string => typeof field === 'string') : [];
    return [{
      target: item.target,
      fields,
      create: item.create === true,
      delete: item.delete === true || fields.includes('removed') || fields.includes('delete'),
    }];
  });
  const exclude = Array.isArray(value.exclude)
    ? value.exclude.filter((item): item is string => typeof item === 'string' && item.length > 0)
    : [];
  const keep = Array.isArray(value.keep)
    ? value.keep.filter((item): item is string => typeof item === 'string' && item.length > 0)
    : [];
  const values = normalizeGrantValues(value.values);
  return { grants, exclude, keep, values };
};

const VALUE_FIELD_HINTS = new Set(['h', 'w', 'x', 'y', 'name', 'title', 'limit', 'model', 'color']);
const BASE_VALUE_FIELDS = new Set(['h', 'w', 'x', 'y', 'name', 'title', 'color', 'chartType', 'dataSource', 'zIndex', 'groupId', 'description']);
const CONFIG_VALUE_FIELDS = new Set([
  'appearance', 'showLegend', 'autoScroll', 'scrollSeconds', 'displayLimit', 'decimalPlaces', 'filterBindings',
  'selectedFields', 'dimensionField', 'valueField', 'valueFields', 'seriesField', 'sources', 'scalarCalc',
  'tableConfig', 'topNLabelField', 'topNValueField', 'chartThemeMode', 'thresholdColors', 'unit', 'unitId',
  'conversionFactor', 'sortByValue', 'stackBars', 'referenceLines',
]);
const STYLE_OBJECTS = new Set(['textStyle', 'shapeStyle']);
const KIND_FIELDS: Record<string, Set<string>> = {
  widget: new Set(['chartType', 'title', 'valueConfig', 'x', 'y', 'w', 'h', 'zIndex']),
  text: new Set(['content', 'textStyle', 'x', 'y', 'w', 'h', 'zIndex']),
  clock: new Set(['format', 'textStyle', 'x', 'y', 'w', 'h', 'zIndex']),
  titleFrame: new Set(['preset', 'content', 'textStyle', 'x', 'y', 'w', 'h', 'zIndex']),
  decoration: new Set(['decorationType', 'preset', 'x', 'y', 'w', 'h', 'zIndex']),
  shape: new Set(['shape', 'shapeStyle', 'x', 'y', 'w', 'h', 'zIndex']),
};
const CHROME_KINDS = new Set(['text', 'clock', 'titleFrame', 'decoration', 'shape']);
const EXCLUSIVE_CHROME_FIELDS = new Set(['content', 'textStyle', 'format', 'preset', 'decorationType', 'shape', 'shapeStyle']);

const nodeKind = (node?: Record<string, unknown>) => {
  if (!node) return '';
  if (typeof node.kind === 'string' && node.kind) return node.kind;
  if (node.chartType || node.valueConfig || node.type === 'widget') return 'widget';
  return '';
};

const classifyGrantKey = (key: string, node?: Record<string, unknown>) => {
  if (key.startsWith('valueConfig.dataSourceParams.')) return { kind: 'param', name: key.slice('valueConfig.dataSourceParams.'.length) };
  if (key.startsWith('dataSourceParams.')) return { kind: 'param', name: key.slice('dataSourceParams.'.length) };
  if (key.startsWith('valueConfig.')) return { kind: 'config', name: key.slice('valueConfig.'.length) };
  const parent = key.split('.')[0];
  const kind = nodeKind(node);
  const owned = KIND_FIELDS[kind];
  if (STYLE_OBJECTS.has(parent)) {
    if (owned?.has(parent)) return { kind: 'chrome', name: key };
    if (CHROME_KINDS.has(kind)) return { kind: 'invalid', name: key };
  }
  if (owned?.has(parent) && !BASE_VALUE_FIELDS.has(parent) && parent !== 'chartType' && parent !== 'valueConfig') {
    return { kind: 'chrome', name: key };
  }
  if (BASE_VALUE_FIELDS.has(key)) {
    if (key === 'title' && owned && !owned.has('title')) return { kind: 'invalid', name: key };
    return { kind: 'base', name: key };
  }
  if (CONFIG_VALUE_FIELDS.has(key)) return { kind: 'config', name: key };
  if (CHROME_KINDS.has(kind) && EXCLUSIVE_CHROME_FIELDS.has(parent) && !owned?.has(parent)) {
    return { kind: 'invalid', name: key };
  }
  if (CHROME_KINDS.has(kind) && owned && !owned.has(key) && !owned.has(parent)) {
    return { kind: 'invalid', name: key };
  }
  if ((kind === 'widget' || kind === '') && EXCLUSIVE_CHROME_FIELDS.has(parent)) {
    return { kind: 'invalid', name: key };
  }
  return { kind: 'param', name: key };
};

const normalizeGrantValues = (raw: unknown): CanvasWriteGrant['values'] => {
  if (!isRecord(raw)) return {};
  const entries = Object.entries(raw);
  if (!entries.length) return {};
  const nested = entries.every(([, item]) => isRecord(item));
  const flat = entries.some(([key, item]) => VALUE_FIELD_HINTS.has(key) || !isRecord(item));
  if (nested && !flat) return raw as CanvasWriteGrant['values'];
  if (flat && !('*' in raw)) return { '*': raw };
  return raw as CanvasWriteGrant['values'];
};

const namesOf = (item: Record<string, unknown> | undefined) => {
  if (!item) return [];
  return [item.name, item.title, item.content].filter((value): value is string => typeof value === 'string' && value.length > 0);
};

const listedId = (tokens: string[], id: string, node?: Record<string, unknown>) => (
  tokens.includes(id) || namesOf(node).some((name) => tokens.includes(name))
);

const excludedId = (grant: CanvasWriteGrant, id: string, node?: Record<string, unknown>) => (
  listedId(grant.exclude, id, node)
);

const keptId = (grant: CanvasWriteGrant, id: string, node?: Record<string, unknown>) => (
  listedId(grant.keep || [], id, node)
);

const CANVAS_TOP_FIELDS = new Set(['otherConfig', 'refreshInterval', 'viewport', 'decorations', 'name', 'description']);

export const grantAllowsCanvasField = (grant: CanvasWriteGrant, field: string) => (
  grant.grants.some((item) => (
    (item.target === '*' || item.target === field)
    && (item.fields.includes('*') || item.fields.includes(field))
  ))
);

const grantFor = (grant: CanvasWriteGrant, id: string, node?: Record<string, unknown>, existing = Boolean(node)) => {
  const names = namesOf(node);
  const matched = grant.grants.filter((item) => {
    if (item.target === id || names.includes(item.target)) return true;
    if (item.target !== '*') return false;
    if (existing && item.create) return item.fields.some((field) => field !== '*');
    return true;
  });
  const fieldsFrom = (item: CanvasWriteGrant['grants'][number]) => (
    existing && item.create && item.target === '*'
      ? item.fields.filter((field) => field !== '*')
      : item.fields
  );
  if (!matched.length) return null;
  return {
    fields: [...new Set(matched.flatMap((item) => fieldsFrom(item)))],
    create: matched.some((item) => item.create),
    delete: matched.some((item) => item.delete),
  };
};

const allows = (entry: { fields: string[] } | null, field: string, node?: Record<string, unknown>) => {
  if (!entry) return false;
  const classified = classifyGrantKey(field, node);
  if (classified.kind === 'invalid') return false;
  if (entry.fields.includes('*')) return true;
  const aliases = [field, classified.name, `valueConfig.${classified.name}`, `dataSourceParams.${classified.name}`];
  if (aliases.some((item) => entry.fields.includes(item))) return true;
  if (classified.kind === 'chrome' && classified.name.includes('.')) {
    const parent = classified.name.split('.')[0];
    if (entry.fields.includes(parent) || entry.fields.includes(`${parent}.*`)) return true;
  }
  if (classified.kind === 'param' || field === 'dataSourceParams' || field.endsWith('dataSourceParams')) {
    if (entry.fields.includes('dataSourceParams') || entry.fields.includes('valueConfig.dataSourceParams')) return true;
    return entry.fields.some((item) => classifyGrantKey(item, node).kind === 'param' && (
      field === 'dataSourceParams' || field.endsWith('dataSourceParams') || classifyGrantKey(item, node).name === classified.name
    ));
  }
  return false;
};

const paramChangeAllowed = (
  grant: CanvasWriteGrant,
  id: string,
  field: string,
  entry: { fields: string[] } | null,
  node?: Record<string, unknown>,
) => {
  if (!field.startsWith('valueConfig.dataSourceParams.')) return true;
  if (entry?.fields.includes('*')) return true;
  const name = field.slice('valueConfig.dataSourceParams.'.length);
  const values = isRecord(grant.values[id]) ? grant.values[id] : isRecord(grant.values['*']) ? grant.values['*'] : undefined;
  const named = values
    ? Object.keys(values).filter((key) => classifyGrantKey(key, node).kind === 'param').map((key) => classifyGrantKey(key, node).name)
    : [];
  if (named.length) return named.includes(name);
  if (entry?.fields.includes('dataSourceParams')) return true;
  return allows(entry, field);
};

const expectedValue = (grant: CanvasWriteGrant, id: string, field: string, node?: Record<string, unknown>) => {
  const item = isRecord(grant.values[id]) ? grant.values[id] : isRecord(grant.values['*']) ? grant.values['*'] : undefined;
  if (!item) return undefined;
  const classified = classifyGrantKey(field, node);
  if (classified.kind === 'param') {
    return item[classified.name] ?? item[`dataSourceParams.${classified.name}`] ?? item[`valueConfig.dataSourceParams.${classified.name}`] ?? item[field];
  }
  if (classified.kind === 'chrome' && classified.name.includes('.')) {
    const [parent, child] = classified.name.split('.');
    const nested = isRecord(item[parent]) ? item[parent] : undefined;
    return item[classified.name] ?? nested?.[child];
  }
  return item[field] ?? item[classified.name] ?? item[`valueConfig.${classified.name}`];
};

const asNumber = (value: unknown) => {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
};

const TRUE_ONLY_FIELDS = new Set(['autoScroll', 'sortByValue', 'stackBars']);

const grantFieldName = (field: string) => (
  field.startsWith('valueConfig.') ? field.slice('valueConfig.'.length) : field
);

const valueOk = (expected: unknown, before: unknown, after: unknown, field: string) => {
  if (isRecord(expected) && (expected.compare === 'gt' || expected.compare === 'lt')) {
    const left = asNumber(before);
    const right = asNumber(after);
    if (left == null || right == null) return false;
    return expected.compare === 'gt' ? right > left : right < left;
  }
  if (expected === false && TRUE_ONLY_FIELDS.has(grantFieldName(field))) {
    return after === false || after == null;
  }
  return sameGrantValue(after, expected);
};

const sameGrantValue = (left: unknown, right: unknown): boolean => {
  if (Object.is(left, right)) return true;
  if (Array.isArray(left) && Array.isArray(right)) {
    return left.length === right.length && left.every((item, index) => sameGrantValue(item, right[index]));
  }
  if (isRecord(left) && isRecord(right)) {
    const leftKeys = Object.keys(left);
    const rightKeys = Object.keys(right);
    if (leftKeys.length !== rightKeys.length) return false;
    return leftKeys.every((key) => Object.prototype.hasOwnProperty.call(right, key) && sameGrantValue(left[key], right[key]));
  }
  return false;
};

const cloneNode = (item: object) => JSON.parse(JSON.stringify(item)) as Record<string, unknown>;

export const restoreCanvasByGrant = (input: {
  beforeNodes: readonly object[];
  afterNodes: readonly object[];
  diffs: CanvasFieldDiff[];
  grant: CanvasWriteGrant;
}): { ok: true; nodes: object[]; restored: CanvasFieldDiff[]; top: Record<string, unknown> } | { ok: false } => {
  const beforeById = new Map(input.beforeNodes.flatMap((item) => {
    const node = item as Record<string, unknown>;
    const id = ident(node);
    return id ? [[id, node] as const] : [];
  }));
  const next = input.afterNodes.map((item) => cloneNode(item));
  const nextById = new Map(next.flatMap((item) => {
    const id = ident(item);
    return id ? [[id, item] as const] : [];
  }));
  const restored: CanvasFieldDiff[] = [];
  const top: Record<string, unknown> = {};

  for (const diff of input.diffs) {
    if (!diff.i) {
      if (diff.kind === 'derived' || DERIVED_FIELDS.has(diff.field) || !CANVAS_TOP_FIELDS.has(diff.field)) continue;
      if (grantAllowsCanvasField(input.grant, diff.field)) {
        top[diff.field] = diff.after;
        continue;
      }
      top[diff.field] = diff.before;
      restored.push(diff);
      continue;
    }
    if (diff.kind === 'derived' || DERIVED_FIELDS.has(diff.field)) continue;
    const before = beforeById.get(diff.i);
    const excluded = excludedId(input.grant, diff.i, before);
    const kept = keptId(input.grant, diff.i, before);
    const entry = grantFor(input.grant, diff.i, before || (diff.after as Record<string, unknown> | undefined), Boolean(before));
    if (diff.field === 'created') {
      const created = (diff.after && typeof diff.after === 'object' ? diff.after : nextById.get(diff.i)) as Record<string, unknown> | undefined;
      const referencedGroup = isGroupNode(created) && next.some((item) => item.groupId === diff.i);
      if (!excluded && (
        (entry && (entry.create || entry.fields.includes('*')))
        || (isGroupNode(created) && (grantAllowsWidgetCreate(input.grant) || referencedGroup))
      )) continue;
      const index = next.findIndex((item) => ident(item) === diff.i);
      if (index >= 0) next.splice(index, 1);
      restored.push(diff);
      continue;
    }
    if (diff.field === 'removed') {
      if (!excluded && !kept && entry?.delete && before) continue;
      if (before && !nextById.has(diff.i)) {
        next.push(cloneNode(before));
        nextById.set(diff.i, next[next.length - 1]);
      }
      restored.push(diff);
      continue;
    }
    const sourceChanged = input.diffs.some((item) => (
      item.i === diff.i && (item.field === 'valueConfig.dataSource' || item.field === 'dataSource')
    ));
    const sourceAllowed = allows(entry, 'dataSource', before) || allows(entry, 'valueConfig.dataSource', before);
    if (sourceChanged && sourceAllowed && diff.field.startsWith('valueConfig.dataSourceParams.')) continue;
    const allowed = !excluded && allows(entry, diff.field, before) && paramChangeAllowed(input.grant, diff.i, diff.field, entry, before);
    const expected = expectedValue(input.grant, diff.i, diff.field, before);
    const valueAllowed = expected === undefined || valueOk(expected, diff.before, diff.after, diff.field);
    if (allowed && valueAllowed) continue;
    const current = nextById.get(diff.i);
    if (!current || !before) return { ok: false };
    if (diff.field.startsWith('valueConfig.dataSourceParams.')) {
      const name = diff.field.slice('valueConfig.dataSourceParams.'.length);
      const config = isRecord(current.valueConfig) ? { ...current.valueConfig } : {};
      const baseline = isRecord(before.valueConfig) && Array.isArray(before.valueConfig.dataSourceParams)
        ? before.valueConfig.dataSourceParams as Array<Record<string, unknown>>
        : [];
      const currentParams = Array.isArray(config.dataSourceParams) ? [...config.dataSourceParams as Array<Record<string, unknown>>] : [];
      const baselineParam = baseline.find((item) => item?.name === name);
      const index = currentParams.findIndex((item) => item?.name === name);
      if (baselineParam) {
        if (index >= 0) currentParams[index] = { ...currentParams[index], ...baselineParam };
        else currentParams.push({ ...baselineParam });
      } else if (index >= 0) {
        currentParams.splice(index, 1);
      }
      config.dataSourceParams = currentParams;
      current.valueConfig = config;
    } else if (diff.field.startsWith('valueConfig.')) {
      const key = diff.field.slice('valueConfig.'.length);
      const config = isRecord(current.valueConfig) ? { ...current.valueConfig } : {};
      const baseline = isRecord(before.valueConfig) ? before.valueConfig : {};
      if (key in baseline) config[key] = baseline[key];
      else delete config[key];
      current.valueConfig = config;
    } else if (diff.field.startsWith('textStyle.') || diff.field.startsWith('shapeStyle.')) {
      const [parent, child] = diff.field.split('.');
      const baseline = isRecord(before[parent]) ? before[parent] : {};
      const nextStyle = isRecord(current[parent]) ? { ...current[parent] } : {};
      if (child in baseline) nextStyle[child] = baseline[child];
      else delete nextStyle[child];
      current[parent] = nextStyle;
    } else if (diff.field in before) {
      current[diff.field] = before[diff.field];
    } else {
      delete current[diff.field];
    }
    restored.push(diff);
  }

  const remainingGroups = new Set(next.flatMap((item) => (isGroupNode(item) ? [ident(item)] : [])).filter(Boolean));
  next.forEach((item) => {
    if (isGroupNode(item) || typeof item.groupId !== 'string' || !item.groupId || remainingGroups.has(item.groupId)) return;
    const before = beforeById.get(ident(item));
    if (before && typeof before.groupId === 'string' && remainingGroups.has(before.groupId)) item.groupId = before.groupId;
    else if (before && 'groupId' in before) item.groupId = before.groupId ?? null;
    else delete item.groupId;
    restored.push({
      i: ident(item),
      field: 'groupId',
      kind: 'submitted',
      before: before?.groupId,
      after: item.groupId,
    });
  });

  const appliedById = new Map(input.afterNodes.flatMap((item) => {
    const node = item as Record<string, unknown>;
    const id = ident(node);
    return id ? [[id, node] as const] : [];
  }));
  next.forEach((item) => {
    if (isGroupNode(item)) return;
    const id = ident(item);
    const before = beforeById.get(id);
    const applied = appliedById.get(id);
    if (!before || !applied) return;
    const membershipReverted = (applied.groupId ?? null) !== (before.groupId ?? null)
      && (item.groupId ?? null) === (before.groupId ?? null);
    if (!membershipReverted) return;
    const entry = grantFor(input.grant, id, before, true);
    LAYOUT_FIELDS.forEach((field) => {
      if (allows(entry, field, before)) return;
      if (JSON.stringify(item[field]) === JSON.stringify(before[field])) return;
      item[field] = before[field];
      restored.push({ i: id, field, kind: 'derived', before: applied[field], after: before[field] });
    });
  });

  return { ok: true, nodes: next, restored, top };
};
