import type { ModuleItem } from '@/app/system-manager/constants/application';
import type { DataItem, FilterQueryItem } from '@/app/system-manager/types/permission';
import { validQueryList } from '@/app/system-manager/utils/grantEditor';

type Translate = (key: string, fallback?: string, values?: Record<string, string>) => string;

export interface RangeSubject {
  id: string;
  name?: string;
}

export interface ModuleDisplayNameOptions {
  app?: string;
  t?: Translate;
}

function itemId(item: unknown): string {
  if (!item || typeof item !== 'object') {
    return '';
  }
  return String((item as { id?: unknown }).id);
}

function isNone(item: unknown): boolean {
  return itemId(item) === '-1';
}

function isAll(item: unknown): boolean {
  return itemId(item) === '0';
}

function isPermissionList(value: unknown): value is unknown[] {
  return Array.isArray(value);
}

const OPSPILOT_MODULES = new Set([
  'bot', 'skill', 'tools', 'knowledge', 'llm_model', 'ocr_model', 'embed_model', 'rerank_model',
]);

export function localizeOpsPilotCatalog(items: ModuleItem[], t: Translate): ModuleItem[] {
  return items.map((item) => {
    const key = item.name === 'provider'
      ? 'system.user.form.objectTypeModel'
      : OPSPILOT_MODULES.has(item.name) ? `system.modules.${item.name}` : undefined;
    return {
      ...item,
      display_name: key ? t(key, item.display_name) : item.display_name,
      ...(item.children && { children: localizeOpsPilotCatalog(item.children, t) }),
    };
  });
}

const OBJECT_TYPE_KEYS: Record<string, { key: string; fallback: string }> = {
  model: { key: 'system.user.form.objectTypeModel', fallback: '模型' },
  instance: { key: 'system.user.form.objectTypeInstance', fallback: '实例' },
  instances: { key: 'system.user.form.objectTypeInstance', fallback: '实例' },
  task: { key: 'system.user.form.objectTypeTask', fallback: '采集任务' },
  policy: { key: 'system.user.form.objectTypePolicy', fallback: '策略' },
  condition: { key: 'system.user.form.objectTypeCondition', fallback: '条件' },
  log_group: { key: 'system.user.form.objectTypeLogGroup', fallback: '日志分组' },
};

function translateCatalogName(
  name: string,
  displayName: string,
  options?: ModuleDisplayNameOptions,
): string {
  const mapped = OBJECT_TYPE_KEYS[name];
  if (!mapped) {
    return displayName || name;
  }
  const cmdbAssetModel = options?.app === 'cmdb' && name === 'model';
  const cmdbAssetInstance = options?.app === 'cmdb' && (name === 'instance' || name === 'instances');
  const key = cmdbAssetModel
    ? 'system.user.form.objectTypeAssetModel'
    : cmdbAssetInstance
      ? 'system.user.form.objectTypeAssetInstance'
      : mapped.key;
  const fallback = cmdbAssetModel ? '资产模型' : cmdbAssetInstance ? '资产实例' : mapped.fallback;
  if (options?.t) {
    return options.t(key, fallback);
  }
  if (displayName && displayName !== 'Model' && displayName !== 'Instance' && displayName !== 'Task'
    && displayName !== 'Policy' && displayName !== 'Condition' && displayName !== 'LogGroup') {
    return displayName;
  }
  return fallback;
}

export interface CatalogNameParts {
  objectType: string;
  resourceName: string;
  full: string;
}

export function moduleDisplayNames(
  modules: ModuleItem[] | undefined,
  options?: ModuleDisplayNameOptions,
): Record<string, string> {
  const labels: Record<string, string> = {};
  Object.entries(moduleDisplayParts(modules, options)).forEach(([key, parts]) => {
    labels[key] = parts.full;
  });
  return labels;
}

export function moduleDisplayParts(
  modules: ModuleItem[] | undefined,
  options?: ModuleDisplayNameOptions,
): Record<string, CatalogNameParts> {
  const labels: Record<string, CatalogNameParts> = {};
  const walk = (items: ModuleItem[], path: string[], parents: string[]) => {
    for (const item of items) {
      if (!item.name) {
        continue;
      }
      const nextPath = [...path, item.name];
      const display = path.length === 0
        ? translateCatalogName(item.name, item.display_name || item.name, options)
        : (item.display_name || item.name);
      const nextParents = [...parents, display];
      const isLeaf = !(Array.isArray(item.children) && (item.children.length > 0 || path.length > 0));
      const objectType = isLeaf && parents.length > 0 ? parents[0] : '';
      const resourceName = isLeaf ? display : nextParents.join(' · ');
      const full = isLeaf && parents.length > 0
        ? `${parents[0]} · ${display}`
        : nextParents.join(' · ');
      const parts = { objectType, resourceName, full };
      labels[nextPath.join('.')] = parts;
      labels[item.name] = { objectType: '', resourceName: display, full: display };
      if (item.children?.length) {
        walk(item.children, nextPath, nextParents);
      }
    }
  };
  const catalog = options?.app === 'opspilot' && options.t
    ? localizeOpsPilotCatalog(modules ?? [], options.t)
    : modules ?? [];
  walk(catalog, [], []);
  return labels;
}

export type RangeLabelMap = Record<string, string | CatalogNameParts>;

function labelFull(value: string | CatalogNameParts | undefined): string {
  if (!value) {
    return '';
  }
  return typeof value === 'string' ? value : value.full;
}

function resolveLabel(path: string[], labels?: RangeLabelMap): string {
  const joined = path.join('.');
  const joinedLabel = labelFull(labels?.[joined]);
  if (joinedLabel) {
    return joinedLabel;
  }
  const leaf = path[path.length - 1] || '';
  return labelFull(labels?.[leaf]) || leaf;
}

function resolveNameParts(path: string[], labels?: RangeLabelMap): CatalogNameParts {
  const joined = labels?.[path.join('.')];
  if (joined && typeof joined !== 'string') {
    return joined;
  }
  const full = resolveLabel(path, labels);
  const parent = path.length > 1 ? labels?.[path[0]] : undefined;
  const objectType = parent && typeof parent !== 'string'
    ? parent.resourceName
    : (typeof parent === 'string' ? parent : '');
  if (objectType && full.startsWith(`${objectType} · `)) {
    return {
      objectType,
      resourceName: full.slice(objectType.length + 3),
      full,
    };
  }
  return { objectType: '', resourceName: full, full };
}

type Level = 'view' | 'operate' | null;

function levelOf(item: unknown): Level {
  if (!item || typeof item !== 'object') {
    return 'operate';
  }
  const permission = (item as { permission?: unknown }).permission;
  if (!Array.isArray(permission) || permission.length === 0) {
    return 'operate';
  }
  const names = permission.map((token) => String(token).toLowerCase());
  if (names.includes('operate')) {
    return 'operate';
  }
  if (names.includes('view')) {
    return 'view';
  }
  return null;
}

function higher(left: Level, right: Level): Level {
  if (left === 'operate' || right === 'operate') {
    return 'operate';
  }
  if (left === 'view' || right === 'view') {
    return 'view';
  }
  return null;
}

function uniqueSpecifics(items: unknown[]): unknown[] {
  const byId = new Map<string, unknown>();
  items.forEach((item) => {
    const id = itemId(item);
    if (!id) {
      return;
    }
    const current = byId.get(id);
    if (!current) {
      byId.set(id, item);
      return;
    }
    if (higher(levelOf(current), levelOf(item)) === 'operate' && levelOf(current) !== 'operate') {
      byId.set(id, item);
    }
  });
  return [...byId.values()];
}

function formatCounts(view: number, operate: number, t: Translate): string | null {
  const sides: string[] = [];
  if (view > 0) {
    sides.push(t('system.user.form.ruleRangeViewOnlyCount', '仅查看·{count}', { count: String(view) }));
  }
  if (operate > 0) {
    sides.push(t('system.user.form.ruleRangeOperateCount', '可操作·{count}', { count: String(operate) }));
  }
  if (sides.length === 0) {
    return null;
  }
  return sides.join(t('system.user.form.ruleRangeJoin', '，'));
}

export interface RuleRangeEntry {
  objectType: string;
  resourceName: string;
  scope: string;
  text: string;
}

function splitRangeLabel(label: string): { objectType: string; resourceName: string } {
  const parts = label.split(' · ').map((item) => item.trim()).filter(Boolean);
  if (parts.length >= 2) {
    return { objectType: parts[0], resourceName: parts.slice(1).join(' · ') };
  }
  return { objectType: '', resourceName: label };
}

function describeLeaf(
  name: string,
  items: unknown[],
  t: Translate,
): RuleRangeEntry | null {
  if (items.length === 0) {
    return null;
  }
  const realItems = items.filter((item) => !isNone(item));
  const allItem = realItems.find((item) => isAll(item));
  const specifics = uniqueSpecifics(realItems.filter((item) => !isAll(item)));
  if (!allItem && specifics.length === 0) {
    return null;
  }
  const allLevel = allItem ? levelOf(allItem) : null;

  let view = 0;
  let operate = 0;
  specifics.forEach((item) => {
    const level = higher(allLevel, levelOf(item));
    if (!allLevel || level !== allLevel) {
      if (level === 'operate') {
        operate += 1;
      } else if (level === 'view') {
        view += 1;
      }
    }
  });

  let scope: string | null = null;
  if (!allLevel) {
    scope = formatCounts(view, operate, t);
  } else if (allLevel === 'view' && operate > 0) {
    scope = t(
      'system.user.form.ruleRangeAllViewAmongOperate',
      '全部可查看，其中 {count} 个可操作',
      { count: String(operate) },
    );
  } else {
    scope = allLevel === 'operate'
      ? t('system.user.form.ruleRangeAllOperate', '全部可操作')
      : t('system.user.form.ruleRangeAllView', '全部仅查看');
  }
  if (!scope) {
    return null;
  }
  const { objectType, resourceName } = splitRangeLabel(name);
  return {
    objectType,
    resourceName,
    scope,
    text: `${name} · ${scope}`,
  };
}

function describeLeafParts(
  parts: CatalogNameParts,
  items: unknown[],
  t: Translate,
): RuleRangeEntry | null {
  const entry = describeLeaf(parts.full, items, t);
  if (!entry) {
    return null;
  }
  return {
    ...entry,
    objectType: parts.objectType,
    resourceName: parts.resourceName,
  };
}

function describeNode(
  name: string,
  value: unknown,
  t: Translate,
  labels: RangeLabelMap | undefined,
  path: string[],
): RuleRangeEntry[] {
  const nextPath = [...path, name];
  if (isPermissionList(value)) {
    const part = describeLeafParts(resolveNameParts(nextPath, labels), value, t);
    return part ? [part] : [];
  }
  if (!value || typeof value !== 'object') {
    return [];
  }
  return Object.entries(value as Record<string, unknown>).flatMap(([key, child]) => (
    describeNode(key, child, t, labels, nextPath)
  ));
}

export function describeRuleRangeEntries(
  rules: DataItem['rules'] | undefined,
  t: Translate,
  labels?: RangeLabelMap,
): RuleRangeEntry[] {
  if (!rules || Object.keys(rules).length === 0) {
    return [];
  }
  return Object.entries(rules).flatMap(([moduleName, value]) => (
    describeNode(moduleName, value, t, labels, [])
  ));
}

export function describeRuleRangeParts(
  rules: DataItem['rules'] | undefined,
  t: Translate,
  labels?: RangeLabelMap,
): string[] {
  return describeRuleRangeEntries(rules, t, labels).map((entry) => entry.text);
}

export function isUnconfiguredRuleRange(rules: DataItem['rules'] | undefined): boolean {
  return describeRuleRangeEntries(rules, (key) => key).length === 0;
}

function walkRuleLeaves(value: unknown, path: string[], visit: (path: string[], items: unknown[]) => void) {
  if (isPermissionList(value)) {
    visit(path, value);
    return;
  }
  if (!value || typeof value !== 'object') {
    return;
  }
  Object.entries(value as Record<string, unknown>).forEach(([key, child]) => {
    walkRuleLeaves(child, [...path, key], visit);
  });
}

function unitForKinds(kinds: Set<GrantObjectKind>, t: Translate): string {
  if (kinds.size === 1 && kinds.has('instance')) {
    return t('system.user.form.ruleRangeUnitInstance', '实例');
  }
  if (kinds.size === 1 && kinds.has('model')) {
    return t('system.user.form.ruleRangeUnitModel', '模型');
  }
  if (kinds.size === 1 && kinds.has('task')) {
    return t('system.user.form.ruleRangeUnitTask', '任务');
  }
  return t('system.user.form.ruleRangeUnitResource', '资源');
}

export interface RuleRangeSummaryText {
  kind: 'unconfigured' | 'none' | 'granted';
  text: string;
}

export function summarizeRuleRange(
  rules: DataItem['rules'] | undefined,
  t: Translate,
): RuleRangeSummaryText {
  if (!rules || Object.keys(rules).length === 0) {
    return { kind: 'unconfigured', text: t('system.permission.noGrantScope', '未配置授权范围') };
  }
  const typeKeys = new Set<string>();
  const specificIds = new Set<string>();
  const kinds = new Set<GrantObjectKind>();
  let hasAll = false;
  let hasSpecific = false;
  let sawLeaf = false;
  let onlyNone = true;
  walkRuleLeaves(rules, [], (path, items) => {
    sawLeaf = true;
    const realItems = items.filter((item) => !isNone(item));
    if (realItems.length === 0) {
      return;
    }
    onlyNone = false;
    typeKeys.add(path.join('.'));
    kinds.add(grantObjectKind(path[0]));
    realItems.forEach((item) => {
      if (isAll(item)) {
        hasAll = true;
        return;
      }
      const id = itemId(item);
      if (!id) {
        return;
      }
      hasSpecific = true;
      specificIds.add(`${path.join('.')}:${id}`);
    });
  });
  if (!sawLeaf || onlyNone) {
    return {
      kind: sawLeaf ? 'none' : 'unconfigured',
      text: sawLeaf
        ? t('system.permission.noPermission', '无权限')
        : t('system.permission.noGrantScope', '未配置授权范围'),
    };
  }
  const typeCount = typeKeys.size;
  const unit = unitForKinds(kinds, t);
  let scope = '';
  if (hasAll && hasSpecific) {
    scope = t('system.user.form.ruleRangeHasAll', '含全部授权');
  } else if (hasAll) {
    scope = t('system.user.form.ruleRangeAllUnit', '全部{unit}', { unit });
  } else {
    scope = t('system.user.form.ruleRangeSpecificCount', '{count} 个{unit}', {
      count: String(specificIds.size),
      unit,
    });
  }
  return {
    kind: 'granted',
    text: t('system.user.form.ruleRangeSummary', '{typeCount} 个类型，{scope}', {
      typeCount: String(typeCount),
      scope,
    }),
  };
}

export function describeRuleRange(
  rules: DataItem['rules'] | undefined,
  t: Translate,
  labels?: RangeLabelMap,
): string {
  const parts = describeRuleRangeEntries(rules, t, labels).map((entry) => entry.text);
  if (parts.length === 0) {
    return t('system.user.form.ruleRangeUnconfigured');
  }
  return parts.join('；');
}

export type GrantObjectKind = 'model' | 'instance' | 'task' | 'resource';

export interface GrantScopeInstance {
  id?: string;
  name?: string;
  ip?: string;
}

export interface GrantScopeCell {
  label: string;
  names: string[];
  count: number;
  specific: boolean;
}

export function grantObjectKind(module?: string): GrantObjectKind {
  if (module === 'model') {
    return 'model';
  }
  if (module === 'instance' || module === 'instances') {
    return 'instance';
  }
  if (module === 'task') {
    return 'task';
  }
  return 'resource';
}

export function uniqueGrantInstances<T extends GrantScopeInstance>(instances: T[]): T[] {
  const seen = new Set<string>();
  const rows: T[] = [];
  instances.forEach((item) => {
    const id = String(item.id || '');
    if (!id || seen.has(id)) {
      return;
    }
    seen.add(id);
    rows.push(item);
  });
  return rows;
}

function allScopeLabel(kind: GrantObjectKind, t: Translate): string {
  if (kind === 'model') {
    return t('system.permission.allModels', '全部模型');
  }
  if (kind === 'instance') {
    return t('system.permission.allInstances', '全部实例');
  }
  if (kind === 'task') {
    return t('system.permission.allTasks', '全部任务');
  }
  return t('system.permission.allResources', '全部资源');
}

function specifiedScopeLabel(kind: GrantObjectKind, count: number, t: Translate): string {
  const values = { count: String(count) };
  if (kind === 'model') {
    return t('system.permission.specifiedModels', '指定模型（{count}）', values);
  }
  if (kind === 'instance') {
    return t('system.permission.specifiedInstances', '指定实例（{count}）', values);
  }
  if (kind === 'task') {
    return t('system.permission.specifiedTasks', '指定任务（{count}）', values);
  }
  return t('system.permission.specifiedResources', '指定资源（{count}）', values);
}

export interface GrantObjectCopy {
  kind: GrantObjectKind;
  allLabel: string;
  specificLabel: string;
  searchPlaceholder: string;
  nameColumn: string;
  allScopeHint: string;
  pickRequired: string;
  noGrantable: string;
  showIp: boolean;
}

export function grantObjectCopy(module: string | undefined, t: Translate): GrantObjectCopy {
  const kind = grantObjectKind(module);
  if (kind === 'model') {
    return {
      kind,
      allLabel: t('system.permission.allModels', '全部模型'),
      specificLabel: t('system.permission.specificModels', '指定模型'),
      searchPlaceholder: t('system.permission.searchModel', '搜索模型名称'),
      nameColumn: t('system.permission.modelName', '模型名称'),
      allScopeHint: t('system.permission.allModelsScope', '全部模型包含当前组织下该类型的现有模型及后续新增模型。'),
      pickRequired: t('system.permission.pickModelsRequired', '请选择需要授权的模型'),
      noGrantable: t('system.permission.noGrantableModels', '当前组织暂无可授权模型'),
      showIp: false,
    };
  }
  if (kind === 'instance') {
    return {
      kind,
      allLabel: t('system.permission.allInstances', '全部实例'),
      specificLabel: t('system.permission.specificInstances', '指定实例'),
      searchPlaceholder: t('system.permission.searchInstance', '搜索实例名称或 IP'),
      nameColumn: t('system.permission.instanceName', '实例名称'),
      allScopeHint: t('system.permission.allInstancesScope', '全部实例包含当前组织下该类型的现有实例及后续新增实例。'),
      pickRequired: t('system.permission.pickInstancesRequired', '请选择需要授权的实例'),
      noGrantable: t('system.permission.noGrantableInstances', '当前组织暂无可授权实例'),
      showIp: true,
    };
  }
  if (kind === 'task') {
    return {
      kind,
      allLabel: t('system.permission.allTasks', '全部任务'),
      specificLabel: t('system.permission.specificTasks', '指定任务'),
      searchPlaceholder: t('system.permission.searchTask', '搜索任务名称'),
      nameColumn: t('system.permission.taskName', '任务名称'),
      allScopeHint: t('system.permission.allTasksScope', '全部任务包含当前组织下该类型的现有任务及后续新增任务。'),
      pickRequired: t('system.permission.pickTasksRequired', '请选择需要授权的任务'),
      noGrantable: t('system.permission.noGrantableTasks', '当前组织暂无可授权任务'),
      showIp: false,
    };
  }
  return {
    kind,
    allLabel: t('system.permission.allResources', '全部资源'),
    specificLabel: t('system.permission.specificResources', '指定资源'),
    searchPlaceholder: t('system.permission.searchResource', '搜索资源名称'),
    nameColumn: t('common.name', '名称'),
    allScopeHint: t('system.permission.allResourcesScope', '全部资源包含当前组织下该类型的现有资源及后续新增资源。'),
    pickRequired: t('system.permission.pickResourcesRequired', '请选择需要授权的资源'),
    noGrantable: t('system.permission.noGrantableResources', '当前组织暂无可授权资源'),
    showIp: false,
  };
}

function formatConditionSummary(queryList: FilterQueryItem[] | undefined, t: Translate): string {
  const items = validQueryList(queryList);
  if (!items.length) {
    return t('system.permission.conditionGrant', '按条件');
  }
  const labels = items.map((item) => {
    const op = item.type.includes('*')
      ? t('FilterBar.fuzzy', '包含')
      : item.type.includes('<>') || item.type.includes('none')
        ? t('FilterBar.notEqual', '不等于')
        : t('FilterBar.exact', '等于');
    const value = item.start && item.end
      ? `${item.start} ~ ${item.end}`
      : Array.isArray(item.value)
        ? item.value.join(',')
        : item.value === undefined || item.value === null
          ? ''
          : String(item.value);
    return value ? `${item.field} ${op} ${value}` : `${item.field} ${op}`;
  });
  return `${t('system.permission.conditionGrant', '按条件')}：${labels.join(t('system.permission.grantSummaryJoin', '，'))}`;
}

export function formatGrantScopeCell(
  grant: { scope: 'all' | 'specific' | 'condition'; instances: GrantScopeInstance[]; query_list?: FilterQueryItem[] },
  module: string | undefined,
  t: Translate,
): GrantScopeCell {
  const kind = grantObjectKind(module);
  if (grant.scope === 'all') {
    return {
      label: allScopeLabel(kind, t),
      names: [],
      count: 0,
      specific: false,
    };
  }
  if (grant.scope === 'condition') {
    return {
      label: formatConditionSummary(grant.query_list, t),
      names: [],
      count: validQueryList(grant.query_list).length,
      specific: false,
    };
  }
  const rows = uniqueGrantInstances(grant.instances);
  const names = rows.map((row) => row.name || String(row.id || '')).filter(Boolean);
  return {
    label: specifiedScopeLabel(kind, rows.length, t),
    names,
    count: rows.length,
    specific: true,
  };
}
