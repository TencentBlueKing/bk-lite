import { toEditValue } from './fieldTransforms';

export type SnmpInterfaceFilterMode = 'all' | 'exclude' | 'include';

export const SNMP_INTERFACE_FILTERS = [
  { tag: 'ifType', include: 'iftype_include', exclude: 'iftype_exclude', lastKey: '_mutex_last_iftype' },
  { tag: 'ifDescr', include: 'ifdescr_include', exclude: 'ifdescr_exclude', lastKey: '_mutex_last_ifdescr' }
] as const;

export const findSnmpInterfaceFilter = (name: string) =>
  SNMP_INTERFACE_FILTERS.find(({ include, exclude }) => name === include || name === exclude);

const EXCLUDE_FIELDS = SNMP_INTERFACE_FILTERS.map(({ exclude }) => exclude);
const INCLUDE_FIELDS = SNMP_INTERFACE_FILTERS.map(({ include }) => include);
export const DEFAULT_SNMP_IFTYPE_EXCLUDE = ['24', '53', '131', '135', '136'];

const hasFilterValues = (value: unknown): boolean => {
  if (value == null || value === '') return false;
  if (Array.isArray(value)) {
    return value.some((item) => String(item ?? '').trim());
  }
  return String(value)
    .split(/[,，]/)
    .some((item) => item.trim());
};

/**
 * 从已下发的黑白名单字段反推采集策略。
 * include 优先于 exclude；两侧皆空视为全部采集。
 */
export const resolveSnmpInterfaceFilterMode = (
  values: Record<string, unknown>
): SnmpInterfaceFilterMode => {
  if (INCLUDE_FIELDS.some((name) => hasFilterValues(values[name]))) return 'include';
  if (EXCLUDE_FIELDS.some((name) => hasFilterValues(values[name]))) return 'exclude';
  return 'all';
};

export const getSnmpInterfaceFilterModePatch = (
  changedValues: Record<string, unknown>,
  defaultIfTypeExclude: unknown = DEFAULT_SNMP_IFTYPE_EXCLUDE
): Record<string, unknown> => {
  const mode = changedValues.interface_filter_mode as SnmpInterfaceFilterMode | undefined;
  if (!mode) return {};

  const fieldsToClear =
    mode === 'all'
      ? [...EXCLUDE_FIELDS, ...INCLUDE_FIELDS]
      : mode === 'exclude'
        ? INCLUDE_FIELDS
        : EXCLUDE_FIELDS;

  const patch = Object.fromEntries(
    fieldsToClear.map((field) => [field, field.startsWith('iftype') ? [] : ''])
  );
  // 切回“排除部分”时恢复产品默认的虚拟接口排除，避免策略名称与实际规则不一致。
  if (mode === 'exclude') {
    patch.iftype_exclude = Array.isArray(defaultIfTypeExclude)
      ? defaultIfTypeExclude.map((value) => String(value).trim()).filter(Boolean)
      : DEFAULT_SNMP_IFTYPE_EXCLUDE;
  }
  return patch;
};

// 空数组写入 tagpass 会过滤所有接口。只清理当前插件声明的字段，保留其他标签。
export function pruneEmptyInterfaceFilters(
  config: {
    tagpass?: Record<string, unknown>;
    tagdrop?: Record<string, unknown>;
    tagexclude?: string[];
  },
  fields: Array<{ name?: string }>,
  values: Record<string, unknown>
) {
  const names = new Set(fields.map((field) => field?.name));
  for (const { include, exclude, tag } of SNMP_INTERFACE_FILTERS) {
    const prune = (field: string, table: 'tagpass' | 'tagdrop') => {
      if (!names.has(field)) return;
      if (!config.tagexclude) config.tagexclude = ['ifType'];
      const tags = config[table];
      if (!tags) return;
      const raw = values[field];
      const value = tag === 'ifDescr' ? toEditValue(raw, { split: ',' }) : raw;
      if (value == null || value === '' || (Array.isArray(value) && !value.length)) {
        delete tags[tag];
        if (!Object.keys(tags).length) delete config[table];
      }
    };
    prune(include, 'tagpass');
    prune(exclude, 'tagdrop');
  }
}
