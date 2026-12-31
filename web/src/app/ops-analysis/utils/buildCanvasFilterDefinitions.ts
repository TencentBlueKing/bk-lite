import type { FilterValue, UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import type { DateRangeValue } from '@/app/ops-analysis/types/dateRange';
import { validateDateRangeValue } from './dateRange';
import { findReusableFilterDefinition } from './scanUnifiedFilterParams';
import type { DiscoveredFilterParam } from './widgetDataTransform';

const defaultForParam = (
  param: DiscoveredFilterParam,
  previous: FilterValue | undefined,
): FilterValue => {
  // 只有 undefined 表示未设置。用户清空的 null 不能回退到数据源默认值。
  let value = previous;
  if (value === undefined) {
    value = param.type === 'timeRange' && typeof param.value === 'number'
      ? { selectValue: param.value }
      : (param.value as FilterValue | undefined) ?? null;
  }
  if (param.type !== 'dateRange' || value === null) return value;
  return validateDateRangeValue(value).valid ? { ...(value as DateRangeValue) } : null;
};

export const buildCanvasFilterDefinitions = (
  discovered: ReadonlyMap<string, DiscoveredFilterParam>,
  previous: UnifiedFilterDefinition[],
  order: 'append' | 'discovery' = 'append',
): UnifiedFilterDefinition[] => {
  let nextOrder = previous.reduce((max, item) => Math.max(max, item.order ?? -1), -1) + 1;

  const definitions = Array.from(discovered, ([id, param], index) => {
    const existing = findReusableFilterDefinition(previous, {
      id,
      key: param.name,
      type: param.type,
      inputConfig: param.inputConfig,
      inputMode: param.inputMode,
    });
    return {
      id,
      key: param.name,
      name: existing?.name || param.suggestedName || param.alias_name || param.name,
      type: param.type,
      defaultValue: defaultForParam(param, existing?.defaultValue),
      order: existing?.order ?? (order === 'discovery' ? index : nextOrder++),
      enabled: existing?.enabled ?? true,
      inputMode: existing?.inputMode,
      options: existing?.options,
      inputConfig: param.preferCatalogOptionDeps
        ? (param.inputConfig ?? existing?.inputConfig)
        : (existing?.inputConfig ?? param.inputConfig),
    };
  });

  // 拓扑按图节点发现顺序输出，其余画布按保存的序号排序。
  if (order === 'discovery') return definitions;
  return definitions.sort((a, b) => {
    const difference = a.order - b.order;
    return difference !== 0 ? difference : a.id.localeCompare(b.id);
  });
};
