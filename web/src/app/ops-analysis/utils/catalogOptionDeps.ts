import type { ParamItem } from '@/app/ops-analysis/types/dataSource';

export const prefersCatalogOptionDeps = (
  source?: { is_build_in?: boolean; build_in_key?: string | null } | null,
) => Boolean(source?.is_build_in || source?.build_in_key);

export const catalogOptionDeps = (
  catalogConfig?: ParamItem['inputConfig'],
  overrideConfig?: ParamItem['inputConfig'],
) => {
  if (!catalogConfig || !overrideConfig) return overrideConfig ?? catalogConfig;
  const next = { ...overrideConfig } as ParamItem['inputConfig'];
  if (catalogConfig && 'optionsSource' in catalogConfig && next && 'optionsSource' in next) {
    next.optionsSource = catalogConfig.optionsSource;
  }
  if (catalogConfig?.control === 'conditionFilter' && next?.control === 'conditionFilter') {
    next.fields = catalogConfig.fields;
  }
  if (
    (catalogConfig?.control === 'select' || catalogConfig?.control === 'radio')
    && next
    && (next.control === 'select' || next.control === 'radio')
  ) {
    if (catalogConfig.multiple !== undefined) next.multiple = catalogConfig.multiple;
    if (catalogConfig.maxCount !== undefined) next.maxCount = catalogConfig.maxCount;
  }
  return next;
};
