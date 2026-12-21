export interface PickerRow {
  id: string;
  name: string;
  ip?: string | null;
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

export type GrantPermission = 'view' | 'operate';

export interface ResourceGrant {
  key: string;
  scope: 'all' | 'specific';
  permission: GrantPermission;
  instances: PickerRow[];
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
  return grants;
}

export function configFromGrants<T extends {
  type?: string;
  allEnabled?: boolean;
  allPermissions?: GrantFlags;
  specificData?: Array<PickerRow & GrantFlags>;
}>(config: T, grants: ResourceGrant[]): T {
  let all: GrantPermission | null = null;
  const instances = new Map<string, PickerRow & GrantFlags>();
  grants.forEach((grant) => {
    if (grant.scope === 'all') {
      all = higherGrantPermission(all, grant.permission);
      return;
    }
    grant.instances.forEach((row) => {
      const id = String(row.id);
      const previous = instances.get(id);
      const permission = higherGrantPermission(
        previous ? (previous.operate ? 'operate' : 'view') : null,
        grant.permission,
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
    ...config,
    type: config.type || 'specific',
    allEnabled: all !== null,
    allPermissions: {
      view: all !== null,
      operate: all === 'operate',
    },
    specificData: Array.from(instances.values()),
  };
}

export function grantSignature(grants: ResourceGrant[]): string {
  const flat = configFromGrants({
    type: 'specific',
    allEnabled: false,
    allPermissions: { view: false, operate: false },
    specificData: [],
  }, grants);
  const all = flat.allEnabled ? (flat.allPermissions.operate ? 'operate' : 'view') : 'none';
  const rows = (flat.specificData || [])
    .map((row) => `${row.id}:${row.operate ? 'operate' : 'view'}`)
    .sort();
  return `${all}|${rows.join(',')}`;
}

export function typeGrantSummary(config: {
  allEnabled?: boolean;
  allPermissions?: GrantFlags;
  specificData?: GrantFlags[];
} | undefined): { all: boolean; count: number; view: boolean; operate: boolean } {
  const specifics = (config?.specificData || []).filter((row) => row.view || row.operate);
  const all = Boolean(config?.allEnabled && config?.allPermissions?.view);
  const operate = Boolean(all && config?.allPermissions?.operate) || specifics.some((row) => row.operate);
  const view = all || specifics.some((row) => row.view) || operate;
  return { all, count: specifics.length, view, operate };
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
    if (byId) {
      return { ...grant, name: byId.name || grant.name };
    }
    const byName = rows.find((row) => row.name && (row.name === grant.id || row.name === grant.name));
    if (!byName) {
      return grant;
    }
    return { ...grant, id: byName.id, name: byName.name };
  });
}

export function pageSelection<T extends { id: string }>(selectedIds: Iterable<string>, pageRows: T[]): T['id'][] {
  const selected = new Set(Array.from(selectedIds, (id) => String(id)));
  return pageRows.filter((row) => selected.has(String(row.id))).map((row) => row.id);
}

export const EFFECTIVE_PREVIEW_LIMIT = 1000;

export interface EffectiveInstance {
  id: string;
  name: string;
  missing: boolean;
  permission: GrantPermission;
  sources: string[];
}

export interface EffectiveGrantMerge {
  rows: EffectiveInstance[];
  futurePermission: GrantPermission | null;
}

export function grantScopeText(grant: ResourceGrant, allLabel: string): string {
  if (grant.scope === 'all') {
    return allLabel;
  }
  return grant.instances.map((row) => row.name || row.id).filter(Boolean).join('、');
}

export function mergeEffectiveGrants(
  grants: ResourceGrant[],
  population: PickerRow[],
  options: { allLabel: string; populationComplete: boolean },
): EffectiveGrantMerge {
  const rows = new Map<string, EffectiveInstance & { hits: number }>();
  const allGrants = grants.filter((grant) => grant.scope === 'all');

  const ensure = (instance: PickerRow, missing: boolean) => {
    const id = String(instance.id);
    const current = rows.get(id);
    if (current) {
      if (!missing) {
        current.missing = false;
      }
      if (instance.name) {
        current.name = instance.name;
      }
      return current;
    }
    const created = {
      id,
      name: instance.name || id,
      missing,
      permission: 'view' as GrantPermission,
      sources: [] as string[],
      hits: 0,
    };
    rows.set(id, created);
    return created;
  };

  const hit = (row: EffectiveInstance & { hits: number }, grant: ResourceGrant) => {
    const source = grantScopeText(grant, options.allLabel);
    if (source && !row.sources.includes(source)) {
      row.sources.push(source);
    }
    row.hits += 1;
    row.permission = row.hits === 1
      ? grant.permission
      : (higherGrantPermission(row.permission, grant.permission) || grant.permission);
  };

  if (allGrants.length > 0) {
    population.forEach((instance) => {
      const row = ensure(instance, false);
      allGrants.forEach((grant) => hit(row, grant));
    });
  }

  grants.filter((grant) => grant.scope === 'specific').forEach((grant) => {
    grant.instances.forEach((instance) => {
      const inOrg = population.some((item) => String(item.id) === String(instance.id));
      const missing = allGrants.length > 0 && options.populationComplete && !inOrg;
      hit(ensure(instance, missing), grant);
    });
  });

  const populationIds = new Set(population.map((item) => String(item.id)));
  const visible = (row: EffectiveInstance & { hits: number } | undefined): EffectiveInstance | undefined => {
    if (!row || row.hits === 0) {
      return undefined;
    }
    return {
      id: row.id,
      name: row.name,
      missing: row.missing,
      permission: row.permission,
      sources: row.sources,
    };
  };
  const ordered = [
    ...population.map((item) => visible(rows.get(String(item.id)))).filter((row): row is EffectiveInstance => Boolean(row)),
    ...[...rows.values()].filter((row) => !populationIds.has(row.id)).map((row) => visible(row)).filter((row): row is EffectiveInstance => Boolean(row)),
  ];
  const futurePermission = allGrants.reduce<GrantPermission | null>(
    (current, grant) => higherGrantPermission(current, grant.permission),
    null,
  );

  return {
    rows: ordered,
    futurePermission,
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
