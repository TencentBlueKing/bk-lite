import { LEVEL_MAP } from '@/app/monitor/constants';

export interface PolicyTemplateItem {
  template_key?: string;
  id?: string | number;
  name?: string;
  description?: string;
  metric_name?: string;
  metric_unit?: string;
  threshold_unit?: string;
  calculation_unit?: string;
  trigger_count?: number;
  threshold?: Array<{
    level?: string;
    method?: string;
    value?: string | number | null;
  }>;
  algorithm?: string;
  group_algorithm?: string;
  query_condition?: {
    type?: string;
    metric_name?: string;
    result_name?: string;
    expression?: string;
    queries?: Array<{ ref?: string; metric_name?: string }>;
    [key: string]: unknown;
  };
  template_group?: string;
  plugin_id?: string | number;
  plugin_display_name?: string;
  plugin_name?: string;
  template_type?: 'builtin' | 'custom';
  deletable?: boolean;
  related_policy_count?: number;
  [key: string]: unknown;
}

export interface TemplateGroup {
  name: string;
  templates: PolicyTemplateItem[];
  selectedCount: number;
}

export interface BulkAssetItem {
  instance_id: string;
  instance_name?: string;
  organization?: number[] | string[] | number | string | Record<string, unknown>;
  organizations?: number[] | string[] | number | string | Record<string, unknown>;
  plugins?: Array<{ id?: string | number; name?: string; display_name?: string }>;
  [key: string]: unknown;
}

export interface BulkAssetSelectionState {
  selectedAssetIds: string[];
  selectedAssets: BulkAssetItem[];
}

export interface BulkAssetPaginationState {
  current: number;
  pageSize: number;
  total: number;
}

export interface BulkConfig {
  name_prefix?: string;
  enable?: boolean;
  schedule?: { type: string; value: number | null };
  period?: { type: string; value: number | null };
  trigger_count?: number;
  notice?: boolean;
  notice_type?: string;
  notice_type_ids?: Array<string | number>;
  notice_users?: string[];
  handlers?: Array<string | number>;
  enable_alerts?: string[];
  no_data_enabled?: boolean;
  no_data_period?: { type: string; value: number | null };
  no_data_recovery_period?: { type: string; value: number };
  no_data_level?: string;
  no_data_alert_name?: string;
  [key: string]: unknown;
}

export interface PolicyPreviewItem {
  key: string;
  name: string;
  metricLabel: string;
  assetScopeLabel: string;
  statusLabel: string;
  statusEnabled: boolean;
}

const LEVEL_ORDER = ['critical', 'error', 'warning'] as const;

const LEVEL_LABELS: Record<string, string> = {
  critical: '严重',
  error: '错误',
  warning: '警告',
};

export interface TemplateThresholdItem {
  level: string;
  label: string;
  method: string;
  value: string | number;
  unitSuffix: string;
  color: string;
}

export const getTemplateThresholdItems = (
  template: PolicyTemplateItem
): TemplateThresholdItem[] => {
  const thresholds = Array.isArray(template.threshold) ? template.threshold : [];
  const unitSuffix = formatUnitSuffix(
    String(template.threshold_unit || template.calculation_unit || template.metric_unit || '')
  );

  return thresholds
    .filter(
      (item) =>
        item?.value !== null &&
        item?.value !== undefined &&
        item?.value !== ''
    )
    .sort((left, right) => {
      const leftIndex = LEVEL_ORDER.indexOf(
        left.level as (typeof LEVEL_ORDER)[number]
      );
      const rightIndex = LEVEL_ORDER.indexOf(
        right.level as (typeof LEVEL_ORDER)[number]
      );
      return (leftIndex === -1 ? 99 : leftIndex) - (rightIndex === -1 ? 99 : rightIndex);
    })
    .map((item) => ({
      level: item.level,
      label: LEVEL_LABELS[item.level] || item.level,
      method: METHOD_LABELS[item.method] || item.method || '>',
      value: item.value,
      unitSuffix,
      color:
        (LEVEL_MAP[item.level as keyof typeof LEVEL_MAP] as string) ||
        'var(--color-text-3)',
    }));
};

const METHOD_LABELS: Record<string, string> = {
  '>': '>',
  '<': '<',
  '=': '=',
  '!=': '≠',
  '>=': '≥',
  '<=': '≤',
};

const ALGORITHM_LABELS: Record<string, string> = {
  avg_over_time: '平均',
  max_over_time: '最大',
  min_over_time: '最小',
  sum_over_time: '求和',
  count_over_time: '点数',
  last_over_time: '末值',
  p90_over_time: 'P90',
  p95_over_time: 'P95',
  p99_over_time: 'P99',
  stddev_over_time: '标准差',
  count_if_over_time: '条件计数',
  rate: '速率',
  changes: '变化次数',
  deriv: '斜率',
};

const GROUP_ALGORITHM_LABELS: Record<string, string> = {
  avg: '平均',
  max: '最大',
  min: '最小',
  sum: '求和',
  count: '计数',
};

const formatUnitSuffix = (unit?: string | null): string => {
  if (!unit || unit === 'none' || unit === 'short') return '';
  if (unit === 'percent' || unit === '%') return '%';
  return unit;
};

export const formatTemplateAlgorithmSummary = (template: PolicyTemplateItem): string => {
  const groupAlgorithm = template.group_algorithm
    ? GROUP_ALGORITHM_LABELS[String(template.group_algorithm).toLowerCase()] ||
      String(template.group_algorithm).toUpperCase()
    : '';
  const algorithm = template.algorithm
    ? ALGORITHM_LABELS[String(template.algorithm).toLowerCase()] ||
      String(template.algorithm).toUpperCase()
    : '';
  if (groupAlgorithm && algorithm) return `${groupAlgorithm} / ${algorithm}`;
  return groupAlgorithm || algorithm || '';
};

export const getTemplateTriggerCount = (
  template: PolicyTemplateItem,
  triggerCount?: number
): number => {
  if (typeof triggerCount === 'number') return triggerCount;
  return typeof template.trigger_count === 'number' ? template.trigger_count : 1;
};

export const getTemplateKey = (template: PolicyTemplateItem): string => {
  if (template.template_key) return String(template.template_key);
  if (template.id !== undefined && template.id !== null && template.id !== '') {
    return String(template.id);
  }
  return [template.plugin_id || '', template.name || '', template.metric_name || '']
    .join(':');
};

export const displayAssetName = (asset: BulkAssetItem): string => {
  if (asset.instance_name) return asset.instance_name;
  const match = asset.instance_id.match(/^\('([^']*)',?\)$/);
  return match?.[1] || asset.instance_id;
};

export const reconcileBulkAssetSelection = (
  previousSelectedAssets: BulkAssetItem[],
  visibleAssets: BulkAssetItem[],
  selectedAssetIds: string[]
): BulkAssetSelectionState => {
  const selectedIdSet = new Set(selectedAssetIds);
  const selectedAssetMap = new Map(
    previousSelectedAssets
      .filter((asset) => selectedIdSet.has(asset.instance_id))
      .map((asset) => [asset.instance_id, asset])
  );

  visibleAssets.forEach((asset) => {
    if (selectedIdSet.has(asset.instance_id)) {
      selectedAssetMap.set(asset.instance_id, asset);
    }
  });

  return {
    selectedAssetIds,
    selectedAssets: selectedAssetIds
      .map((instanceId) => selectedAssetMap.get(instanceId))
      .filter((asset): asset is BulkAssetItem => Boolean(asset)),
  };
};

export const changeBulkAssetPage = (
  pagination: BulkAssetPaginationState,
  page: number,
  pageSize: number
): BulkAssetPaginationState => ({
  ...pagination,
  current: pageSize === pagination.pageSize ? page : 1,
  pageSize,
});

export const resetBulkAssetPageForSearch = (
  pagination: BulkAssetPaginationState
): BulkAssetPaginationState => ({
  ...pagination,
  current: 1,
});

const getTemplateGroupName = (template: PolicyTemplateItem): string =>
  template.template_group ||
  template.plugin_display_name ||
  template.plugin_name ||
  String(template.plugin_id || '--');

export const getTemplateMetricName = (template: PolicyTemplateItem): string =>
  String(template.metric_name || template.query_condition?.metric_name || '').trim();

export const formatTemplateListName = (
  template: PolicyTemplateItem,
  siblings: PolicyTemplateItem[] = []
): string => {
  const name = String(template.name || '').trim() || '--';
  const sameNameCount = siblings.filter(
    (item) => String(item.name || '').trim() === String(template.name || '').trim()
  ).length;
  if (sameNameCount <= 1) return name;
  const metric = getTemplateMetricName(template);
  const plugin = String(
    template.plugin_display_name || template.plugin_name || template.plugin_id || ''
  ).trim();
  const suffix =
    metric ||
    plugin ||
    (template.id !== undefined && template.id !== null && template.id !== ''
      ? `ID ${template.id}`
      : '');
  return suffix ? `${name}（${suffix}）` : name;
};

export const buildDistinctPolicyNames = (
  templates: PolicyTemplateItem[],
  namePrefix = ''
): string[] => {
  const prefix = namePrefix.trim();
  const bases = templates.map((template) => {
    const metric = getTemplateMetricName(template);
    const templateName = String(template.name || metric || '').trim();
    return [prefix, templateName].filter(Boolean).join('-') || metric || '策略';
  });
  const baseCounts = bases.reduce<Record<string, number>>((counts, base) => {
    counts[base] = (counts[base] || 0) + 1;
    return counts;
  }, {});
  const used = new Set<string>();
  return templates.map((template, index) => {
    let name = bases[index];
    const metric = getTemplateMetricName(template);
    const templateName = String(template.name || metric || '').trim();
    if (baseCounts[bases[index]] > 1 && metric && metric !== templateName) {
      name = `${name}-${metric}`;
    }
    let candidate = name;
    let suffix = 2;
    while (used.has(candidate)) {
      candidate = `${name}-${suffix}`;
      suffix += 1;
    }
    used.add(candidate);
    return candidate;
  });
};

export const getMetricLabel = (template: PolicyTemplateItem): string =>
  `${template.plugin_display_name || template.plugin_name || template.plugin_id || '--'} - ${getTemplateMetricName(template) || '--'}`;

export const groupPolicyTemplates = (
  templates: PolicyTemplateItem[],
  selectedKeys: string[] = []
): TemplateGroup[] => {
  const selectedSet = new Set(selectedKeys);
  const groupMap = new Map<string, PolicyTemplateItem[]>();
  templates.forEach((template) => {
    const groupName = getTemplateGroupName(template);
    const list = groupMap.get(groupName) || [];
    list.push(template);
    groupMap.set(groupName, list);
  });

  return Array.from(groupMap.entries()).map(([name, list]) => ({
    name,
    templates: list,
    selectedCount: list.filter((item) => selectedSet.has(getTemplateKey(item))).length,
  }));
};

export const toggleTemplateSelection = (
  selectedKeys: string[],
  template: PolicyTemplateItem
): string[] => {
  const key = getTemplateKey(template);
  return selectedKeys.includes(key)
    ? selectedKeys.filter((item) => item !== key)
    : [...selectedKeys, key];
};

export const selectTemplateGroup = (
  selectedKeys: string[],
  groupTemplates: PolicyTemplateItem[],
  checked: boolean
): string[] => {
  const keys = groupTemplates.map(getTemplateKey);
  if (!checked) {
    return selectedKeys.filter((key) => !keys.includes(key));
  }
  return Array.from(new Set([...selectedKeys, ...keys]));
};

export const clearTemplateSelection = (): string[] => [];

export const containsBuiltinTemplate = (
  templates: PolicyTemplateItem[]
): boolean => templates.some(
  (item) => item.template_type === 'builtin' || item.deletable === false
);

export const canDeleteTemplates = (
  templates: PolicyTemplateItem[]
): boolean => templates.length > 0 && !containsBuiltinTemplate(templates);

type TranslateFn = (
  id: string,
  defaultMessage?: string,
  values?: Record<string, string | number>
) => string;

export const buildAssetScopeLabel = (
  assets: BulkAssetItem[],
  t?: TranslateFn
): string => {
  if (!assets.length) return '--';
  const assetNames = assets.map(displayAssetName);
  const previewNames = assetNames.slice(0, 3).join('、');
  if (assetNames.length <= 3) {
    return t
      ? t('monitor.events.coverInstances', '覆盖 {count} 个实例：{names}', {
        count: assetNames.length,
        names: previewNames,
      })
      : `覆盖 ${assetNames.length} 个实例：${assetNames.join('、')}`;
  }
  return t
    ? t('monitor.events.coverInstancesMore', '覆盖 {count} 个实例：{names} 等', {
      count: assetNames.length,
      names: previewNames,
    })
    : `覆盖 ${assetNames.length} 个实例：${previewNames} 等`;
};

export const buildPolicyPreview = (
  templates: PolicyTemplateItem[],
  assets: BulkAssetItem[],
  config: BulkConfig,
  t?: TranslateFn
): PolicyPreviewItem[] => {
  const prefix = (config.name_prefix || '').trim();
  const assetScopeLabel = buildAssetScopeLabel(assets, t);
  const policyNames = buildDistinctPolicyNames(templates, prefix);
  const enabledLabel = t ? t('common.enable', '启用') : '启用';
  const disabledLabel = t ? t('monitor.events.inactive', '停用') : '停用';
  return templates.map((template, index) => ({
    key: getTemplateKey(template),
    name: policyNames[index],
    metricLabel: getMetricLabel(template),
    assetScopeLabel,
    statusLabel: config.enable === false ? disabledLabel : enabledLabel,
    statusEnabled: config.enable !== false,
  }));
};

export const getPrimaryNoticeType = (
  noticeTypeIds: Array<string | number> = [],
  channels: Array<{ id: string | number; channel_type?: string }> = []
): string => {
  const firstId = noticeTypeIds[0];
  if (firstId === undefined) return '';
  const channel = channels.find((item) => String(item.id) === String(firstId));
  return channel?.channel_type || '';
};

export const ALERT_CENTER_NATS_METHOD = 'receive_alert_events';

export const pickAlertCenterChannelIds = (
  channels: Array<{ id?: string | number; channel_type?: string }>
): Array<string | number> =>
  channels
    .filter(
      (item) =>
        item.channel_type === 'nats' &&
        item.id !== undefined &&
        item.id !== null &&
        item.id !== ''
    )
    .map((item) => item.id as string | number);

const mergeNoticeTypeIds = (
  current: Array<string | number> = [],
  extra: Array<string | number> = []
): Array<string | number> => {
  const merged: Array<string | number> = [];
  const seen = new Set<string>();
  for (const id of [...current, ...extra]) {
    if (id === undefined || id === null || id === '') continue;
    const key = String(id);
    if (seen.has(key)) continue;
    seen.add(key);
    merged.push(id);
  }
  return merged;
};

const excludeNoticeTypeIds = (
  current: Array<string | number> = [],
  remove: Array<string | number> = []
): Array<string | number> => {
  const removeSet = new Set(remove.map(String));
  return current.filter((id) => !removeSet.has(String(id)));
};

export const applyPushAlertCenterToNotice = ({
  pushAlertCenter,
  noticeTypeIds = [],
  noticeUsers = [],
  alertCenterChannelIds = [],
  channels = []
}: {
  pushAlertCenter: boolean;
  noticeTypeIds?: Array<string | number>;
  noticeUsers?: string[];
  alertCenterChannelIds?: Array<string | number>;
  channels?: Array<{ id: string | number; channel_type?: string }>;
}): Partial<BulkConfig> => {
  const nextIds = pushAlertCenter
    ? mergeNoticeTypeIds(noticeTypeIds, alertCenterChannelIds)
    : excludeNoticeTypeIds(noticeTypeIds, alertCenterChannelIds);
  const selectedTypes = channels
    .filter((item) => nextIds.some((id) => String(id) === String(item.id)))
    .map((item) => item.channel_type);
  const onlyNats =
    selectedTypes.length > 0 && selectedTypes.every((type) => type === 'nats');
  return {
    ...(pushAlertCenter ? { notice: true } : {}),
    notice_type_ids: nextIds,
    notice_type: getPrimaryNoticeType(nextIds, channels),
    notice_users: onlyNats ? [] : noticeUsers
  };
};

export const normalizeBulkConfig = (
  config: BulkConfig,
  channels: Array<{ id: string | number; channel_type?: string }> = []
): BulkConfig => {
  const enableAlerts = new Set(config.enable_alerts || ['threshold']);
  enableAlerts.add('threshold');

  const noDataEnabled = Boolean(config.no_data_enabled);
  if (noDataEnabled) {
    enableAlerts.add('no_data');
  } else {
    enableAlerts.delete('no_data');
  }

  const noticeTypeIds = config.notice_type_ids || [];
  const normalized: BulkConfig = {
    ...config,
    trigger_count: config.trigger_count || 1,
    enable_alerts: Array.from(enableAlerts),
    notice_type: getPrimaryNoticeType(noticeTypeIds, channels),
  };

  if (!normalized.notice) {
    normalized.notice_type = '';
    normalized.notice_type_ids = [];
    normalized.notice_users = [];
  }

  normalized.handlers = [];

  if (noDataEnabled) {
    const noDataPeriod = config.no_data_period || { type: 'min', value: 5 };
    normalized.no_data_period = noDataPeriod;
    normalized.no_data_recovery_period = config.no_data_recovery_period || noDataPeriod;
    normalized.no_data_level = config.no_data_level || 'warning';
    normalized.no_data_alert_name = config.no_data_alert_name || '无数据告警';
  } else {
    delete normalized.no_data_period;
    delete normalized.no_data_recovery_period;
    delete normalized.no_data_level;
    delete normalized.no_data_alert_name;
  }

  return normalized;
};

export const TEMPLATE_DURATION_DEFAULT = { type: 'min', value: 5 } as const;

const BULK_SEC_MIN = 10;
const BULK_SEC_MAX = 59;

/** 批量里分钟、小时仍只要求至少 1。换成秒后落到 10–59 以外就清空，不改成 10。 */
export const bulkDurationValueAfterUnitChange = (
  value: unknown,
  unit: string
): number | null => {
  if (typeof value !== 'number' || !Number.isInteger(value)) {
    return null;
  }
  if (unit === 'sec') {
    return value >= BULK_SEC_MIN && value <= BULK_SEC_MAX ? value : null;
  }
  return value >= 1 ? value : null;
};

export const bulkDurationNumberBounds = (unit?: string) =>
  unit === 'sec' ? { min: BULK_SEC_MIN, max: BULK_SEC_MAX } : { min: 1 };

export const resolveTemplateDuration = (
  value: unknown
): { type: string; value: number } => {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    return { type: TEMPLATE_DURATION_DEFAULT.type, value };
  }
  if (value && typeof value === 'object') {
    const item = value as { type?: unknown; value?: unknown };
    const numeric =
      typeof item.value === 'number' ? item.value : Number(item.value);
    if (Number.isFinite(numeric) && numeric > 0) {
      return {
        type:
          typeof item.type === 'string' && item.type
            ? item.type
            : TEMPLATE_DURATION_DEFAULT.type,
        value: numeric,
      };
    }
  }
  return {
    type: TEMPLATE_DURATION_DEFAULT.type,
    value: TEMPLATE_DURATION_DEFAULT.value,
  };
};

interface OrganizationOption {
  value?: string | number;
  label?: string;
  name?: string;
  children?: OrganizationOption[];
}

const findOrganizationLabel = (
  organizations: OrganizationOption[],
  value: string | number
): string | null => {
  const valueText = String(value);
  for (const organization of organizations) {
    if (String(organization.value) === valueText) {
      return organization.label || organization.name || null;
    }
    const childLabel = findOrganizationLabel(organization.children || [], value);
    if (childLabel) return childLabel;
  }
  return null;
};

export const getAssetOrganizationText = (
  asset: Pick<BulkAssetItem, 'organization' | 'organizations'>,
  organizations: OrganizationOption[] = []
): string => {
  const organization = asset.organization || asset.organizations;
  if (!organization) return '--';
  const values = Array.isArray(organization) ? organization : [organization];
  const labels = values
    .map((item) => {
      if (typeof item === 'string' || typeof item === 'number') {
        return findOrganizationLabel(organizations, item) || String(item);
      }
      if (item && typeof item === 'object') {
        const record = item as Record<string, unknown>;
        return String(record.name || record.label || '');
      }
      return '';
    })
    .filter(Boolean);
  return labels.length ? labels.join(',') : '--';
};

export const getAssetCollectionTemplateLabels = (
  asset: Pick<BulkAssetItem, 'plugins'>
): string[] => {
  return (asset.plugins || [])
    .map((plugin) => plugin.display_name || plugin.name || plugin.id)
    .filter((label): label is string | number => label !== undefined && label !== null)
    .map(String);
};

export const buildBulkApplyPayload = ({
  monitorObjectId,
  templates,
  assets,
  config,
}: {
  monitorObjectId: string | number;
  templates: PolicyTemplateItem[];
  assets: BulkAssetItem[];
  config: BulkConfig;
}) => ({
  monitor_object: monitorObjectId,
  template_keys: templates.map((template) => template.template_key),
  asset_ids: assets.map((asset) => asset.instance_id),
  config: {
    ...config,
    handlers: [],
  },
});
