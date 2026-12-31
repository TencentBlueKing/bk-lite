import type {
  DynamicOptionsSource,
  InputControlConfig,
  InputOption,
} from '@/app/ops-analysis/types/dataSource';
import {
  isRejectedQueryParams,
  normalizeQueryParamsForStorage,
  type OptionsQueryValidationIssue,
} from '@/app/ops-analysis/utils/optionsQueryParamRefs';

export const ORGANIZATION_PARAM_RUNTIME_KEY = 'organization_param';

interface LegacyOptionsEntity {
  inputConfig?: InputControlConfig | { control?: string; multiple?: boolean };
  options?: InputOption[];
  inputMode?: string;
}

interface SourceLike {
  id: number;
  name?: string;
  rest_api?: string;
  build_in_key?: string | null;
}

export type OptionSourceStatus =
  | { status: 'resolved'; id: number }
  | { status: 'ambiguous' }
  | { status: 'missing' };

const optionSourceRef = (
  source: { sourceRef?: { type?: string; value?: string } },
): string => (
  source.sourceRef?.type === 'rest_api' && typeof source.sourceRef.value === 'string'
    ? source.sourceRef.value
    : ''
);

/** 在一份候选清单里按身份解析。同地址多条时不取第一条。清单不全时，纯路径的唯一结果仍可能是假唯一，运行时要走全表接口。 */
export const classifyOptionSource = (
  source: {
    sourceId?: number;
    builtinKey?: string;
    sourceRef?: { type?: string; value?: string };
  },
  dataSources: SourceLike[],
): OptionSourceStatus => {
  if (typeof source.sourceId === 'number') {
    return { status: 'resolved', id: source.sourceId };
  }
  const builtinKey = source.builtinKey?.trim();
  if (builtinKey) {
    const restored = dataSources.filter((item) => item.build_in_key === builtinKey);
    if (restored.length === 1) return { status: 'resolved', id: restored[0].id };
    if (restored.length > 1) return { status: 'ambiguous' };
  }
  const ref = optionSourceRef(source);
  if (!ref) return { status: 'missing' };
  const named = dataSources.filter((item) => (
    (typeof item.name === 'string' && item.name.length > 0 && `${item.name}::${item.rest_api || ''}` === ref)
    || item.build_in_key === ref
  ));
  const candidates = named.length > 0
    ? named
    : dataSources.filter((item) => (item.rest_api || '') === ref);
  if (candidates.length === 1) return { status: 'resolved', id: candidates[0].id };
  if (candidates.length > 1) return { status: 'ambiguous' };
  return { status: 'missing' };
};

export const isOptionInputControl = (
  config?: InputControlConfig,
): config is Extract<InputControlConfig, { control: 'select' | 'radio' }> =>
  config?.control === 'select' || config?.control === 'radio';

export interface NormalizeInputConfigResult {
  config?: InputControlConfig;
  queryParamIssue?: OptionsQueryValidationIssue;
}

const normalizeStoredQueryParams = (
  config: InputControlConfig,
): NormalizeInputConfigResult => {
  if (config.control === 'conditionFilter') {
    if (config.fields.kind !== 'dynamic' || !config.fields.queryParams) return { config };
    const normalized = normalizeQueryParamsForStorage(config.fields.queryParams);
    if (isRejectedQueryParams(normalized)) {
      const fields = { ...config.fields };
      delete fields.queryParams;
      return { config: { ...config, fields }, queryParamIssue: normalized.issue };
    }
    const queryParams = normalized.queryParams;
    if (JSON.stringify(queryParams ?? null) === JSON.stringify(config.fields.queryParams)) return { config };
    const fields = { ...config.fields };
    if (queryParams) fields.queryParams = queryParams;
    else delete fields.queryParams;
    return { config: { ...config, fields } };
  }
  if (config.control !== 'select' && config.control !== 'radio') return { config };
  if (config.optionsSource?.type !== 'dynamic' || !config.optionsSource.queryParams) return { config };
  const normalized = normalizeQueryParamsForStorage(config.optionsSource.queryParams);
  if (isRejectedQueryParams(normalized)) {
    const optionsSource: DynamicOptionsSource = { ...config.optionsSource };
    delete optionsSource.queryParams;
    return {
      config: { ...config, optionsSource },
      queryParamIssue: normalized.issue,
    };
  }
  const queryParams = normalized.queryParams;
  const current = config.optionsSource.queryParams;
  if (JSON.stringify(queryParams ?? null) === JSON.stringify(current)) return { config };
  const optionsSource: DynamicOptionsSource = { ...config.optionsSource };
  if (queryParams) optionsSource.queryParams = queryParams;
  else delete optionsSource.queryParams;
  return { config: { ...config, optionsSource } };
};

export const normalizeInputConfigResult = (
  entity?: LegacyOptionsEntity | null,
): NormalizeInputConfigResult => {
  if (!entity) return {};
  if (entity.inputConfig) {
    if (entity.inputConfig.control === 'organization') {
      return { config: { control: 'organization' } };
    }
    return normalizeStoredQueryParams(entity.inputConfig as InputControlConfig);
  }
  if (entity.inputMode === 'organization') {
    return { config: { control: 'organization' } };
  }
  if (Array.isArray(entity.options) && entity.options.length > 0) {
    return {
      config: {
        control: 'select',
        optionsSource: {
          type: 'static',
          staticItems: entity.options,
        },
      },
    };
  }
  return {};
};

export const normalizeInputConfig = (
  entity?: LegacyOptionsEntity | null,
): InputControlConfig | undefined => normalizeInputConfigResult(entity).config;

export const isOrganizationControl = (
  entity?: LegacyOptionsEntity | null,
): boolean => normalizeInputConfig(entity)?.control === 'organization';

export const toSingleOrganizationValue = (value: unknown): number | undefined => {
  if (typeof value !== 'string' && typeof value !== 'number') return undefined;
  const normalized = Number(value);
  return Number.isNaN(normalized) ? undefined : normalized;
};

export const extractDataSourceItems = (
  response: unknown,
): Record<string, unknown>[] => {
  if (Array.isArray(response)) return response as Record<string, unknown>[];
  if (!response || typeof response !== 'object') return [];

  const record = response as Record<string, unknown>;
  if (Array.isArray(record.items)) return record.items as Record<string, unknown>[];

  const data = record.data;
  if (data && typeof data === 'object' && Array.isArray((data as Record<string, unknown>).items)) {
    return (data as Record<string, unknown>).items as Record<string, unknown>[];
  }

  return [];
};

const optionLabel = (item: Record<string, unknown>, labelField: string): string => {
  const label = String(item[labelField] ?? '');
  if (labelField !== 'option_label' || label !== '') return label;
  const name = String(item.display_name ?? '');
  const plugin = String(item.monitor_plugin_name ?? '').trim();
  return plugin ? `${name}（${plugin}）` : name;
};

export const mapDynamicItems = (
  items: Record<string, unknown>[],
  valueField: string,
  labelField: string,
): InputOption[] => {
  return items
    .filter((item): item is Record<string, unknown> => {
      return item !== null && typeof item === 'object' && !Array.isArray(item);
    })
    .map((item) => {
      const value = item[valueField];
      if (value === undefined || value === null) return null;
      if (typeof value !== 'string' && typeof value !== 'number') return null;
      const option: InputOption = {
        value,
        label: optionLabel(item, labelField),
      };
      if (Array.isArray(item.legacy_ids)) {
        option.legacyIds = item.legacy_ids.filter(
          (legacy): legacy is string | number => typeof legacy === 'string' || typeof legacy === 'number',
        );
      }
      return option;
    })
    .filter((item): item is InputOption => item !== null);
};

export const resolveDynamicSourceId = (
  source: DynamicOptionsSource,
  dataSources: SourceLike[],
): number | undefined => {
  const classified = classifyOptionSource(source, dataSources);
  return classified.status === 'resolved' ? classified.id : undefined;
};
