import type { FilterQueryItem, PermissionConfig } from '../types/permission';

export type GrantScope = 'all' | 'specific' | 'condition';

export type GrantPermission = 'view' | 'operate';

export interface PickerRow {
  id: string;
  name: string;
  ip?: string | null;
  permission?: GrantPermission;
}

export interface GrantFlags {
  view: boolean;
  operate: boolean;
}

export function rowMatches(row: PickerRow, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) {
    return true;
  }
  if ((row.name || '').toLowerCase().includes(needle)) {
    return true;
  }
  return Boolean(row.ip) && String(row.ip).toLowerCase().includes(needle);
}

export function newSpecificSelection<T extends PickerRow>(row: T): T & GrantFlags {
  return {
    ...row,
    view: true,
    operate: false,
  };
}

export interface ResourceGrant {
  key: string;
  scope: GrantScope;
  permission: GrantPermission;
  instances: PickerRow[];
  query_list?: FilterQueryItem[];
}

export const CONDITION_ID_PREFIX = 'condition:';

export function isConditionRuleId(id: unknown): boolean {
  return String(id || '').startsWith(CONDITION_ID_PREFIX);
}

export function validQueryList(items: FilterQueryItem[] | undefined): FilterQueryItem[] {
  return (items || []).filter((item) => {
    if (!item?.field || !item?.type) {
      return false;
    }
    if (item.type === 'empty' || item.type === 'not_empty') {
      return true;
    }
    if (item.type === 'time') {
      return Boolean(item.start && item.end);
    }
    if (Array.isArray(item.value)) {
      return item.value.length > 0;
    }
    return item.value !== undefined && item.value !== null && String(item.value) !== '';
  });
}

export function instancePermission(row: { permission?: GrantPermission }, fallback: GrantPermission): GrantPermission {
  return row.permission === 'operate' || row.permission === 'view' ? row.permission : fallback;
}

let grantKey = 0;

export function nextGrantKey(): string {
  grantKey += 1;
  return `grant-${grantKey}`;
}

export function higherGrantPermission(
  left: GrantPermission | null,
  right: GrantPermission | null,
): GrantPermission | null {
  if (left === 'operate' || right === 'operate') {
    return 'operate';
  }
  if (left === 'view' || right === 'view') {
    return 'view';
  }
  return null;
}

export function grantsFromConfig(config: {
  allEnabled?: boolean;
  allPermissions?: GrantFlags;
  specificData?: Array<PickerRow & Partial<GrantFlags>>;
  conditionData?: Array<{
    id: string;
    name?: string;
    view?: boolean;
    operate?: boolean;
    query_list?: FilterQueryItem[];
  }>;
} | undefined): ResourceGrant[] {
  if (!config) {
    return [];
  }
  const grants: ResourceGrant[] = [];
  if (config.allEnabled && (config.allPermissions?.view || config.allPermissions?.operate)) {
    grants.push({
      key: 'all',
      scope: 'all',
      permission: config.allPermissions?.operate ? 'operate' : 'view',
      instances: [],
    });
  }
  const grouped: Record<GrantPermission, PickerRow[]> = { view: [], operate: [] };
  (config.specificData || []).forEach((row) => {
    if (!row.view && !row.operate) {
      return;
    }
    const permission: GrantPermission = row.operate ? 'operate' : 'view';
    grouped[permission].push({
      id: String(row.id),
      name: row.name,
      ip: row.ip,
    });
  });
  (['view', 'operate'] as const).forEach((permission) => {
    if (!grouped[permission].length) {
      return;
    }
    grants.push({
      key: `specific-${permission}`,
      scope: 'specific',
      permission,
      instances: grouped[permission],
    });
  });
  (config.conditionData || []).forEach((row) => {
    const query_list = validQueryList(row.query_list);
    if (!query_list.length) {
      return;
    }
    grants.push({
      key: String(row.id),
      scope: 'condition',
      permission: row.operate ? 'operate' : 'view',
      instances: [],
      query_list,
    });
  });
  return grants;
}

export function flattenGrants(grants: ResourceGrant[]): {
  allEnabled: boolean;
  allPermissions: GrantFlags;
  specificData: Array<PickerRow & GrantFlags>;
  conditionData: Array<{
    id: string;
    name: string;
    view: boolean;
    operate: boolean;
    query_list: FilterQueryItem[];
  }>;
} {
  let all: GrantPermission | null = null;
  const instances = new Map<string, PickerRow & GrantFlags>();
  const conditions: Array<{
    id: string;
    name: string;
    view: boolean;
    operate: boolean;
    query_list: FilterQueryItem[];
  }> = [];
  grants.forEach((grant) => {
    if (grant.scope === 'all') {
      all = higherGrantPermission(all, grant.permission);
      return;
    }
    if (grant.scope === 'condition') {
      const query_list = validQueryList(grant.query_list);
      if (!query_list.length) {
        return;
      }
      const id = isConditionRuleId(grant.key) ? grant.key : `${CONDITION_ID_PREFIX}${grant.key}`;
      conditions.push({
        id,
        name: '按条件',
        view: true,
        operate: grant.permission === 'operate',
        query_list,
      });
      return;
    }
    grant.instances.forEach((row) => {
      const id = String(row.id);
      const previous = instances.get(id);
      const permission = higherGrantPermission(
        previous ? (previous.operate ? 'operate' : 'view') : null,
        instancePermission(row, grant.permission),
      );
      instances.set(id, {
        id,
        name: row.name || previous?.name || id,
        ip: row.ip ?? previous?.ip,
        view: permission !== null,
        operate: permission === 'operate',
      });
    });
  });
  return {
    allEnabled: all !== null,
    allPermissions: {
      view: all !== null,
      operate: all === 'operate',
    },
    specificData: Array.from(instances.values()),
    conditionData: conditions,
  };
}

export function configFromGrants(config: PermissionConfig, grants: ResourceGrant[]): PermissionConfig {
  return {
    ...config,
    type: config.type || 'specific',
    ...flattenGrants(grants),
  };
}

export function replaceAllGrant(permission: GrantPermission): ResourceGrant[] {
  return [{
    key: 'all',
    scope: 'all',
    permission,
    instances: [],
  }];
}

export function setGrantsPermission(
  grants: ResourceGrant[],
  permission: GrantPermission,
): ResourceGrant[] {
  return grants.map((grant) => ({
    ...grant,
    permission,
    instances: grant.instances.map((row) => ({ ...row, permission })),
  }));
}

export function existingGrantPermission(
  grants: ResourceGrant[],
  resourceId: string,
  excludeKey?: string,
): GrantPermission | null {
  const id = String(resourceId);
  let permission: GrantPermission | null = null;
  grants.forEach((grant) => {
    if (excludeKey && grant.key === excludeKey) {
      return;
    }
    if (grant.scope === 'all') {
      permission = higherGrantPermission(permission, grant.permission);
      return;
    }
    grant.instances.forEach((row) => {
      if (String(row.id) === id) {
        permission = higherGrantPermission(permission, instancePermission(row, grant.permission));
      }
    });
  });
  return permission;
}

export function grantAddsPermission(grants: ResourceGrant[], incoming: ResourceGrant): boolean {
  const others = grants.filter((grant) => grant.key !== incoming.key);
  if (incoming.scope === 'all') {
    const current = findAllGrant(others);
    if (!current) {
      return true;
    }
    return current.permission !== 'operate' && incoming.permission === 'operate';
  }
  if (incoming.scope === 'condition') {
    const query_list = validQueryList(incoming.query_list);
    if (!query_list.length) {
      return false;
    }
    const signature = JSON.stringify(query_list);
    const current = others
      .filter((grant) => grant.scope === 'condition' && JSON.stringify(validQueryList(grant.query_list)) === signature)
      .reduce<GrantPermission | null>((permission, grant) => higherGrantPermission(permission, grant.permission), findAllGrant(others)?.permission ?? null);
    return higherGrantPermission(current, incoming.permission) !== current;
  }
  if (incoming.instances.length === 0) {
    return false;
  }
  return incoming.instances.some((row) => {
    const current = existingGrantPermission(others, String(row.id));
    const next = instancePermission(row, incoming.permission);
    return higherGrantPermission(current, next) !== current;
  });
}

export function upsertGrant(grants: ResourceGrant[], grant: ResourceGrant): ResourceGrant[] {
  const exists = grants.some((item) => item.key === grant.key);
  const next = exists
    ? grants.map((item) => (item.key === grant.key ? grant : item))
    : [...grants, grant];
  return next;
}

export function findAllGrant(grants: ResourceGrant[]): ResourceGrant | undefined {
  return grants.find((grant) => grant.scope === 'all');
}

export function specificGrantCannotLowerAll(
  grants: ResourceGrant[],
  incoming: ResourceGrant,
): boolean {
  const allGrant = findAllGrant(grants.filter((grant) => grant.key !== incoming.key));
  if (!allGrant || incoming.scope !== 'specific' || allGrant.permission !== 'operate') {
    return false;
  }
  if (incoming.instances.length === 0) {
    return incoming.permission === 'view';
  }
  return incoming.instances.some((row) => instancePermission(row, incoming.permission) === 'view');
}

export function specificGrantKeepsHigherPermission(
  grants: ResourceGrant[],
  incoming: ResourceGrant,
): boolean {
  if (incoming.scope !== 'specific') {
    return false;
  }
  const current = new Map<string, GrantPermission>();
  grants.filter((grant) => grant.key !== incoming.key && grant.scope === 'specific').forEach((grant) => {
    grant.instances.forEach((row) => {
      const id = String(row.id);
      current.set(id, higherGrantPermission(current.get(id) ?? null, instancePermission(row, grant.permission)) || 'view');
    });
  });
  return incoming.instances.some((row) => {
    const previous = current.get(String(row.id));
    const next = instancePermission(row, incoming.permission);
    return previous === 'operate' && next === 'view';
  });
}

export function specificInstancesFromGrants(grants: ResourceGrant[]): PickerRow[] {
  const merged = new Map<string, PickerRow>();
  grants.filter((grant) => grant.scope === 'specific').forEach((grant) => {
    grant.instances.forEach((row) => {
      const id = String(row.id);
      const previous = merged.get(id);
      const permission = higherGrantPermission(
        previous?.permission ?? null,
        instancePermission(row, grant.permission),
      ) || 'view';
      merged.set(id, {
        id,
        name: row.name || previous?.name || id,
        ip: row.ip ?? previous?.ip,
        permission,
      });
    });
  });
  return [...merged.values()];
}

export function grantSignature(grants: ResourceGrant[]): string {
  return grants.map((grant) => {
    const ids = grant.instances.map((row) => `${row.id}:${instancePermission(row, grant.permission)}`).sort();
    const query = grant.scope === 'condition' ? JSON.stringify(validQueryList(grant.query_list)) : '';
    return `${grant.key}:${grant.scope}:${grant.permission}:${ids.join(',')}:${query}`;
  }).join('|');
}

type GrantSummaryTranslate = (key: string, fallback?: string, values?: Record<string, string>) => string;

export function formatCollapsedGrantSummary(
  grants: ResourceGrant[],
  t: GrantSummaryTranslate,
): string {
  if (!grants.length) {
    return t('system.permission.noGrantConfigured', '暂未配置授权');
  }
  const allGrant = findAllGrant(grants);
  const merged = new Map<string, GrantPermission>();
  const conditionCount = grants.filter((grant) => grant.scope === 'condition' && validQueryList(grant.query_list).length > 0).length;
  grants.forEach((grant) => {
    if (grant.scope !== 'specific') {
      return;
    }
    grant.instances.forEach((row) => {
      const id = String(row.id || '');
      if (!id) {
        return;
      }
      const next = instancePermission(row, grant.permission);
      const current = merged.get(id);
      merged.set(id, current === 'operate' || next === 'operate' ? 'operate' : 'view');
    });
  });
  const operateCount = [...merged.values()].filter((permission) => permission === 'operate').length;
  const viewCount = merged.size - operateCount;
  if (allGrant?.permission === 'operate') {
    return t('system.user.form.ruleRangeAllOperate', '全部可操作');
  }
  if (allGrant?.permission === 'view') {
    if (operateCount > 0) {
      return t(
        'system.permission.allViewPlusOperate',
        '全部仅查看，另有 {count} 个可操作',
        { count: String(operateCount) },
      );
    }
    return t('system.user.form.ruleRangeAllView', '全部仅查看');
  }
  const parts: string[] = [];
  if (viewCount > 0) {
    parts.push(t('system.user.form.ruleRangeViewOnly', '{count} 个仅查看', { count: String(viewCount) }));
  }
  if (operateCount > 0) {
    parts.push(t('system.user.form.ruleRangeOperate', '{count} 个可操作', { count: String(operateCount) }));
  }
  if (conditionCount > 0) {
    parts.push(t('system.permission.conditionGrantCount', '{count} 条按条件', { count: String(conditionCount) }));
  }
  return parts.join(t('system.permission.grantSummaryJoin', '，'))
    || t('system.permission.noGrantConfigured', '暂未配置授权');
}

export function typeGrantSummary(config: {
  allEnabled?: boolean;
  allPermissions?: GrantFlags;
  specificData?: GrantFlags[];
  conditionData?: GrantFlags[];
} | undefined): { all: boolean; count: number; view: boolean; operate: boolean } {
  const specifics = (config?.specificData || []).filter((row) => row.view || row.operate);
  const conditions = (config?.conditionData || []).filter((row) => row.view || row.operate);
  const all = Boolean(config?.allEnabled && config?.allPermissions?.view);
  const operate = Boolean(all && config?.allPermissions?.operate) || specifics.some((row) => row.operate) || conditions.some((row) => row.operate);
  const view = all || specifics.some((row) => row.view) || conditions.some((row) => row.view) || operate;
  return { all, count: specifics.length + conditions.length, view, operate };
}

export function effectiveFlags(
  specific: GrantFlags | undefined,
  allGrant: GrantFlags | null,
): GrantFlags {
  const operate = Boolean(specific?.operate) || Boolean(allGrant?.operate);
  const view = Boolean(specific?.view) || Boolean(allGrant?.view) || operate;
  return { view, operate };
}

export function retargetGrants<T extends { id: string; name: string }>(
  grants: T[],
  rows: PickerRow[],
): T[] {
  return grants.map((grant) => {
    const byId = rows.find((row) => String(row.id) === String(grant.id));
    if (!byId) {
      return grant;
    }
    return { ...grant, name: byId.name || grant.name };
  });
}

export function pageSelection<T extends { id: string }>(selectedIds: Iterable<string>, pageRows: T[]): T['id'][] {
  const selected = new Set(Array.from(selectedIds, (id) => String(id)));
  return pageRows.filter((row) => selected.has(String(row.id))).map((row) => row.id);
}

const ID_LOOKUP_APPS = new Set(['cmdb', 'monitor', 'log', 'job']);
const ID_LOOKUP_BATCH = 50;
const ID_LOOKUP_CONCURRENCY = 3;

function rememberPickerRow(rows: Map<string, PickerRow>, row: PickerRow, wanted: Set<string>) {
  const id = String(row.id);
  if (wanted.size > 0 && !wanted.has(id)) {
    return;
  }
  rows.set(id, {
    id,
    name: row.name || id,
    ip: row.ip,
  });
}

async function lookupResourceIds(
  getAppData: (args: { params: Record<string, unknown> }) => Promise<{ items?: PickerRow[]; count?: number }>,
  params: {
    app: string;
    module: string;
    childModule: string;
    groupId: string;
    signal?: { cancelled: boolean };
  },
  wanted: Set<string>,
): Promise<Map<string, PickerRow>> {
  const rows = new Map<string, PickerRow>();
  const ids = [...wanted];
  const chunks: string[][] = [];
  for (let index = 0; index < ids.length; index += ID_LOOKUP_BATCH) {
    chunks.push(ids.slice(index, index + ID_LOOKUP_BATCH));
  }
  let nextChunk = 0;
  const workers = Array.from({ length: Math.min(ID_LOOKUP_CONCURRENCY, chunks.length) }, async () => {
    while (nextChunk < chunks.length) {
      if (params.signal?.cancelled || [...wanted].every((id) => rows.has(id))) {
        return;
      }
      const chunk = chunks[nextChunk];
      nextChunk += 1;
      const data = await getAppData({
        params: {
          app: params.app,
          module: params.module,
          child_module: params.childModule,
          page: 1,
          page_size: chunk.length,
          group_id: params.groupId,
          ids: chunk.join(','),
        },
      });
      if (!Array.isArray(data?.items)) {
        throw new Error('resource lookup failed');
      }
      data.items.forEach((row) => rememberPickerRow(rows, row, wanted));
    }
  });
  await Promise.all(workers);
  return rows;
}

export async function scanResourceRows(
  getAppData: (args: { params: Record<string, unknown> }) => Promise<{ items?: PickerRow[]; count?: number }>,
  params: {
    app: string;
    module: string;
    childModule: string;
    groupId: string;
    ids?: string[];
    signal?: { cancelled: boolean };
  },
): Promise<Map<string, PickerRow>> {
  const wanted = new Set((params.ids || []).map((id) => String(id)).filter(Boolean));
  if (wanted.size > 0 && ID_LOOKUP_APPS.has(params.app)) {
    return lookupResourceIds(getAppData, params, wanted);
  }
  const rows = new Map<string, PickerRow>();
  let page = 1;
  let seen = 0;
  let total = Number.POSITIVE_INFINITY;
  while (seen < total) {
    if (params.signal?.cancelled) {
      break;
    }
    const data = await getAppData({
      params: {
        app: params.app,
        module: params.module,
        child_module: params.childModule,
        page,
        page_size: 100,
        group_id: params.groupId,
      },
    });
    if (!Array.isArray(data?.items)) {
      throw new Error('resource lookup failed');
    }
    const items = data.items;
    total = Number(data?.count ?? items.length);
    items.forEach((row) => rememberPickerRow(rows, row, wanted));
    if (wanted.size > 0 && [...wanted].every((id) => rows.has(id))) {
      break;
    }
    if (items.length === 0) {
      break;
    }
    seen += items.length;
    page += 1;
  }
  return rows;
}

export function withLiveResource<T extends { name?: string; ip?: string | null }>(row: T, live?: PickerRow): T {
  if (!live) {
    return row;
  }
  return {
    ...row,
    name: live.name || row.name,
    ip: live.ip ?? row.ip,
  };
}

export function keepSelection(
  selected: Map<string, GrantFlags>,
  id: string,
  checked: boolean,
): Map<string, GrantFlags> {
  const next = new Map(selected);
  if (!checked) {
    next.delete(id);
    return next;
  }
  if (!next.has(id)) {
    next.set(id, { view: true, operate: false });
  }
  return next;
}
