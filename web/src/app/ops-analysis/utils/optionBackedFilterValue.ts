import type { FilterValue, UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import type { InputOption } from '@/app/ops-analysis/types/dataSource';
import { isOptionInputControl } from '@/app/ops-analysis/utils/paramInputConfigUtils';

const optionKey = (value: string | number): string => `${typeof value}:${String(value)}`;

export const isDynamicOptionFilter = (
  definition: Pick<UnifiedFilterDefinition, 'inputConfig'>,
): boolean => {
  const config = definition.inputConfig;
  return Boolean(
    config
    && isOptionInputControl(config)
    && config.optionsSource.type === 'dynamic',
  );
};

/** 只保留当前选项列表里真实存在的值；一个都对不上时清空。 */
export const retainFilterValueInOptions = (
  value: FilterValue | null | undefined,
  options: Array<Pick<InputOption, 'value'>>,
): FilterValue => {
  const keys = new Set(options.map((option) => optionKey(option.value)));
  const keep = (item: string | number) => keys.has(optionKey(item));

  if (Array.isArray(value)) {
    const kept = value.filter(
      (item): item is string | number =>
        (typeof item === 'string' || typeof item === 'number') && keep(item),
    );
    return kept.length ? kept : null;
  }
  if (typeof value === 'string' || typeof value === 'number') {
    return keep(value) ? value : null;
  }
  return value ?? null;
};

export const areFilterValuesEqual = (
  left: FilterValue | null | undefined,
  right: FilterValue | null | undefined,
): boolean => {
  if (Array.isArray(left) || Array.isArray(right)) {
    if (!Array.isArray(left) || !Array.isArray(right) || left.length !== right.length) {
      return false;
    }
    return left.every((item, index) => item === right[index]);
  }
  return (left ?? null) === (right ?? null);
};

export type OptionBackedFilterReconcileMode = 'live' | 'reset';

/**
 * 用已经成功拿到的选项列表校正筛选值。
 * 还没写入时才套用默认值；用户清空（null）不会被异步默认值盖回去。
 * 对得上的留下，一个都对不上就清空。加载中和失败不会调用这里，原值保持不变。
 * 没有变化时返回 undefined。reset 把 null 当成“回到默认值”。
 */
export const reconcileOptionBackedFilterValue = (
  definition: Pick<UnifiedFilterDefinition, 'defaultValue'>,
  current: FilterValue | null | undefined,
  options: Array<Pick<InputOption, 'value'>>,
  mode: OptionBackedFilterReconcileMode = 'live',
): FilterValue | undefined => {
  if (mode === 'live' && current === null) return undefined;
  if (options.length === 0) return undefined;
  const source = current === undefined || current === null
    ? (definition.defaultValue ?? null)
    : current;
  const retained = retainFilterValueInOptions(source, options);
  if (areFilterValuesEqual(retained, current ?? null)) return undefined;
  return retained;
};

/**
 * 打开报表时保留传入的动态选项值。
 * 选项列表回来后由筛选栏把校正写入已应用初值，这里不再先清空。
 */
export const retainOpeningFilterValues = (
  definitions: UnifiedFilterDefinition[],
  values: Record<string, FilterValue>,
): Record<string, FilterValue> => {
  const next = { ...values };
  definitions.forEach((definition) => {
    if (!isDynamicOptionFilter(definition)) return;
    if (!Object.prototype.hasOwnProperty.call(values, definition.id)) return;
    next[definition.id] = values[definition.id];
  });
  return next;
};
