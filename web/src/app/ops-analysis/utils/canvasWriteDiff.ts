/**
 * 合并、默认补齐、筛选重建和跟随同步之后的真实画布差异。
 * 阶段 2 只识别并报告，不按授权恢复字段。
 */

export type CanvasDiffKind = 'submitted' | 'derived' | 'business' | 'spill';

export interface CanvasFieldDiff {
  i?: string;
  field: string;
  kind: CanvasDiffKind;
  before: unknown;
  after: unknown;
}

const BUSINESS_KEYS = new Set([
  'dataSource',
  'dataSourceParams',
  'filterBindings',
  'dimensionField',
  'valueField',
  'valueFields',
  'selectedFields',
  'scalarCalc',
  'sources',
  'tableConfig',
  'topNLabelField',
  'topNValueField',
  'chartType',
]);

const DERIVED_WIDGET_KEYS = new Set(['x', 'y', 'w', 'h']);

const isRecord = (value: unknown): value is Record<string, unknown> => (
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)
);

const ident = (item: Record<string, unknown>) => {
  const value = item.i ?? item.id;
  return typeof value === 'string' && value ? value : '';
};

const same = (left: unknown, right: unknown) => JSON.stringify(left) === JSON.stringify(right);

const widgetConfig = (item: Record<string, unknown>) => (
  isRecord(item.valueConfig) ? item.valueConfig : undefined
);

const proposalItems = (proposal: { layout?: unknown; items?: unknown; groups?: unknown }) => {
  const items = new Map<string, Record<string, unknown>>();
  const take = (raw: unknown) => {
    if (!Array.isArray(raw)) return;
    raw.forEach((item) => {
      if (!isRecord(item)) return;
      const id = ident(item);
      if (id) items.set(id, item);
    });
  };
  take(proposal.layout);
  take(proposal.items);
  take(proposal.groups);
  return items;
};

const mentionedIds = (proposal: { layout?: unknown; items?: unknown; groups?: unknown }) => (
  new Set(proposalItems(proposal).keys())
);

const proposalWroteLayout = (
  proposalById: Map<string, Record<string, unknown>>,
  id: string,
  key: string,
) => {
  const item = proposalById.get(id);
  return Boolean(item && item[key] != null);
};

export const diffCanvasWrite = (input: {
  beforeNodes: readonly object[];
  afterNodes: readonly object[];
  beforeFilters?: unknown;
  afterFilters?: unknown;
  beforeFilterValues?: unknown;
  afterFilterValues?: unknown;
  proposal: { layout?: unknown; items?: unknown; groups?: unknown };
  beforeOtherConfig?: unknown;
  afterOtherConfig?: unknown;
  beforeRefreshInterval?: unknown;
  afterRefreshInterval?: unknown;
  beforeViewport?: unknown;
  afterViewport?: unknown;
  beforeDecorations?: unknown;
  afterDecorations?: unknown;
}): CanvasFieldDiff[] => {
  const diffs: CanvasFieldDiff[] = [];
  const proposalById = proposalItems(input.proposal);
  const mentioned = mentionedIds(input.proposal);
  const beforeById = new Map(
    input.beforeNodes.flatMap((item) => {
      const node = item as Record<string, unknown>;
      const id = ident(node);
      return id ? [[id, node] as const] : [];
    }),
  );
  const afterById = new Map(
    input.afterNodes.flatMap((item) => {
      const node = item as Record<string, unknown>;
      const id = ident(node);
      return id ? [[id, node] as const] : [];
    }),
  );

  for (const [id, before] of beforeById) {
    const after = afterById.get(id);
    if (!after) {
      diffs.push({
        i: id,
        field: 'removed',
        kind: mentioned.has(id) ? 'submitted' : 'spill',
        before,
        after: undefined,
      });
      continue;
    }
    const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
    keys.forEach((key) => {
      if (key === 'valueConfig') return;
      if (same(before[key], after[key])) return;
      const mentionedNode = mentioned.has(id);
      const derivedLayout = DERIVED_WIDGET_KEYS.has(key) && !proposalWroteLayout(proposalById, id, key);
      const kind = derivedLayout ? 'derived' : (mentionedNode ? 'submitted' : 'spill');
      if ((key === 'textStyle' || key === 'shapeStyle') && (isRecord(before[key]) || isRecord(after[key]))) {
        const beforeStyle = isRecord(before[key]) ? before[key] : {};
        const afterStyle = isRecord(after[key]) ? after[key] : {};
        const styleKeys = new Set([...Object.keys(beforeStyle), ...Object.keys(afterStyle)]);
        styleKeys.forEach((styleKey) => {
          if (same(beforeStyle[styleKey], afterStyle[styleKey])) return;
          diffs.push({
            i: id,
            field: `${key}.${styleKey}`,
            kind,
            before: beforeStyle[styleKey],
            after: afterStyle[styleKey],
          });
        });
        return;
      }
      diffs.push({
        i: id,
        field: key,
        kind,
        before: before[key],
        after: after[key],
      });
    });
    const beforeConfig = widgetConfig(before) || {};
    const afterConfig = widgetConfig(after) || {};
    const configKeys = new Set([...Object.keys(beforeConfig), ...Object.keys(afterConfig)]);
    configKeys.forEach((key) => {
      if (same(beforeConfig[key], afterConfig[key])) return;
      if (key === 'dataSourceParams') {
        const beforeParams = Array.isArray(beforeConfig[key]) ? beforeConfig[key] as Array<Record<string, unknown>> : [];
        const afterParams = Array.isArray(afterConfig[key]) ? afterConfig[key] as Array<Record<string, unknown>> : [];
        const names = new Set([
          ...beforeParams.map((item) => String(item?.name || '')).filter(Boolean),
          ...afterParams.map((item) => String(item?.name || '')).filter(Boolean),
        ]);
        names.forEach((name) => {
          const beforeValue = beforeParams.find((item) => item?.name === name)?.value;
          const afterValue = afterParams.find((item) => item?.name === name)?.value;
          if (same(beforeValue, afterValue)) return;
          diffs.push({
            i: id,
            field: `valueConfig.dataSourceParams.${name}`,
            kind: mentioned.has(id) ? 'business' : 'spill',
            before: beforeValue,
            after: afterValue,
          });
        });
        return;
      }
      diffs.push({
        i: id,
        field: `valueConfig.${key}`,
        kind: mentioned.has(id)
          ? (BUSINESS_KEYS.has(key) ? 'business' : 'submitted')
          : 'spill',
        before: beforeConfig[key],
        after: afterConfig[key],
      });
    });
  }

  for (const [id, after] of afterById) {
    if (beforeById.has(id)) continue;
    diffs.push({
      i: id,
      field: 'created',
      kind: mentioned.has(id) ? 'submitted' : 'spill',
      before: undefined,
      after,
    });
  }

  if (!same(input.beforeFilters, input.afterFilters)) {
    diffs.push({
      field: 'filters',
      kind: 'derived',
      before: input.beforeFilters,
      after: input.afterFilters,
    });
  }
  if (!same(input.beforeFilterValues, input.afterFilterValues)) {
    diffs.push({
      field: 'filterValues',
      kind: 'derived',
      before: input.beforeFilterValues,
      after: input.afterFilterValues,
    });
  }
  const topFields: Array<[string, unknown, unknown]> = [
    ['otherConfig', input.beforeOtherConfig, input.afterOtherConfig],
    ['refreshInterval', input.beforeRefreshInterval, input.afterRefreshInterval],
    ['viewport', input.beforeViewport, input.afterViewport],
    ['decorations', input.beforeDecorations, input.afterDecorations],
  ];
  topFields.forEach(([field, before, after]) => {
    if (before === undefined && after === undefined) return;
    if (same(before, after)) return;
    diffs.push({ field, kind: 'submitted', before, after });
  });
  return diffs;
};

const nodeId = (item: object) => ident(item as Record<string, unknown>);

export const changedAppliedIds = (beforeNodes: readonly object[], afterNodes: readonly object[]) => {
  const beforeById = new Map(beforeNodes.flatMap((item) => {
    const id = nodeId(item);
    return id ? [[id, item] as const] : [];
  }));
  const afterById = new Map(afterNodes.flatMap((item) => {
    const id = nodeId(item);
    return id ? [[id, item] as const] : [];
  }));
  const changed: Array<{ submittedId: string; appliedId: string }> = [];
  afterById.forEach((after, id) => {
    const before = beforeById.get(id);
    if (!before || !same(before, after)) changed.push({ submittedId: id, appliedId: id });
  });
  beforeById.forEach((_before, id) => {
    if (!afterById.has(id)) changed.push({ submittedId: id, appliedId: id });
  });
  return changed;
};
