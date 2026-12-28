import { describe, expect, it } from 'vitest';
import {
  convertApiDataToFormData,
  convertPermissionsForApi,
  listPermissionLeaves,
} from '../permissionTreeUtils';
import {
  effectiveFlags,
  keepSelection,
  newSpecificSelection,
  pageSelection,
  retargetGrants,
  rowMatches,
  configFromGrants,
  grantsFromConfig,
  flattenGrants,
  replaceAllGrant,
  setGrantsPermission,
  scanResourceRows,
  withLiveResource,
  formatCollapsedGrantSummary,
  typeGrantSummary,
  upsertGrant,
} from '../grantEditor';

describe('grant editor', () => {
  it('stores an all-instances grant and specific grants together', () => {
    const saved = convertPermissionsForApi({
      type: 'specific',
      allEnabled: true,
      allPermissions: { view: true, operate: false },
      specificData: [
        { id: 'uuid-1', name: 'web-1', view: true, operate: true },
        { id: 'uuid-2', name: 'web-2', view: true, operate: true },
      ],
    });
    const opened = convertApiDataToFormData(saved);

    expect(opened.allEnabled).toBe(true);
    expect(opened.allPermissions).toEqual({ view: true, operate: false });
    expect(opened.specificData.map((item) => item.id)).toEqual(['uuid-1', 'uuid-2']);
    expect(opened.specificData.every((item) => item.operate)).toBe(true);
  });

  it('round trips a CMDB condition grant without treating it as a named instance', () => {
    const saved = convertPermissionsForApi({
      type: 'specific',
      allEnabled: false,
      allPermissions: { view: false, operate: false },
      specificData: [
        { id: 'uuid-1', name: 'web-1', view: true, operate: false },
      ],
      conditionData: [{
        id: 'condition:linux',
        name: '按条件',
        view: true,
        operate: true,
        query_list: [{ field: 'os_type', type: 'str=', value: 'Linux' }],
      }],
    });
    expect(saved).toEqual([
      { id: 'uuid-1', name: 'web-1', permission: ['View'] },
      {
        id: 'condition:linux',
        name: '按条件',
        permission: ['View', 'Operate'],
        scope: 'condition',
        query_list: [{ field: 'os_type', type: 'str=', value: 'Linux' }],
      },
    ]);
    const opened = convertApiDataToFormData(saved);
    expect(opened.specificData.map((item) => item.id)).toEqual(['uuid-1']);
    expect(opened.conditionData).toEqual([{
      id: 'condition:linux',
      name: '按条件',
      view: true,
      operate: true,
      query_list: [{ field: 'os_type', type: 'str=', value: 'Linux' }],
    }]);
    expect(grantsFromConfig(opened).map((grant) => grant.scope)).toEqual(['specific', 'condition']);
  });

  it('drops empty condition rows on save', () => {
    const saved = convertPermissionsForApi({
      type: 'specific',
      allEnabled: false,
      allPermissions: { view: false, operate: false },
      specificData: [],
      conditionData: [{
        id: 'condition:empty',
        name: '按条件',
        view: true,
        operate: false,
        query_list: [{ field: 'os_type', type: 'str=', value: '' }],
      }],
    });
    expect(saved).toEqual([{ id: '-1', name: 'specific', permission: [] }]);
  });

  it('shows the higher permission and does not lower an operate-all grant', () => {
    expect(effectiveFlags(
      { view: true, operate: false },
      { view: true, operate: true },
    )).toEqual({ view: true, operate: true });
    expect(effectiveFlags(
      { view: true, operate: true },
      { view: true, operate: false },
    )).toEqual({ view: true, operate: true });
  });

  it('defaults a new selection to view-only and keeps it across pages', () => {
    const picked = newSpecificSelection({ id: 'uuid-3', name: 'web-3', ip: '10.0.0.3' });
    expect(picked).toMatchObject({ view: true, operate: false, ip: '10.0.0.3' });

    let selected = keepSelection(new Map(), 'uuid-1', true);
    selected = keepSelection(selected, 'uuid-3', true);
    expect(pageSelection(selected.keys(), [{ id: 'uuid-3' }, { id: 'uuid-4' }])).toEqual(['uuid-3']);
    expect(selected.has('uuid-1')).toBe(true);
  });

  it('keeps the saved identity and only refreshes the name of the same id', () => {
    const saved = retargetGrants(
      [{ id: 'web-1', name: 'web-1', view: true, operate: false }],
      [{ id: 'uuid-1', name: 'web-1', ip: '10.0.0.8' }],
    );
    expect(saved).toEqual([
      { id: 'web-1', name: 'web-1', view: true, operate: false },
    ]);
    expect(retargetGrants(
      [{ id: 'uuid-1', name: 'web-1', view: true, operate: false }],
      [{ id: 'uuid-1', name: 'web-renamed' }],
    )).toEqual([
      { id: 'uuid-1', name: 'web-renamed', view: true, operate: false },
    ]);
  });

  it('searches name, and ip only when the row has one', () => {
    const host = { id: 'uuid-1', name: 'web-a', ip: '10.0.0.8' };
    const rack = { id: 'uuid-2', name: 'rack-a', ip: null };
    expect(rowMatches(host, 'web')).toBe(true);
    expect(rowMatches(host, '10.0.0')).toBe(true);
    expect(rowMatches(rack, 'rack')).toBe(true);
    expect(rowMatches(rack, '10.0.0')).toBe(false);
    expect(rowMatches(host, '')).toBe(true);
  });

  it('summarizes a type as all, a count, or both', () => {
    expect(typeGrantSummary({
      allEnabled: true,
      allPermissions: { view: true, operate: false },
      specificData: [],
    })).toEqual({ all: true, count: 0, view: true, operate: false });
    expect(typeGrantSummary({
      allEnabled: false,
      allPermissions: { view: true, operate: false },
      specificData: [
        { view: true, operate: false },
        { view: false, operate: false },
      ],
    })).toEqual({ all: false, count: 1, view: true, operate: false });
    expect(typeGrantSummary(undefined)).toEqual({ all: false, count: 0, view: false, operate: false });
  });

  it('summarizes collapsed grants without double-counting the same resource', () => {
    const t = (key: string, fallback?: string, values?: Record<string, string>) => {
      const template = fallback || key;
      if (!values) {
        return template;
      }
      return template.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
    };
    expect(formatCollapsedGrantSummary([], t)).toBe('暂未配置授权');
    expect(formatCollapsedGrantSummary([
      { key: 'all', scope: 'all', permission: 'view', instances: [] },
    ], t)).toBe('全部仅查看');
    expect(formatCollapsedGrantSummary([
      { key: 'all', scope: 'all', permission: 'view', instances: [] },
      { key: 'op', scope: 'specific', permission: 'operate', instances: [{ id: '1', name: 'a' }, { id: '1', name: 'a' }] },
    ], t)).toBe('全部仅查看，另有 1 个可操作');
    expect(formatCollapsedGrantSummary([
      { key: 'v', scope: 'specific', permission: 'view', instances: [{ id: '1', name: 'a' }, { id: '2', name: 'b' }] },
      { key: 'o', scope: 'specific', permission: 'operate', instances: [{ id: '2', name: 'b' }] },
    ], t)).toBe('1 个仅查看，1 个可操作');
  });

  it('flattens several grants and keeps the higher permission on a shared instance', () => {
    const flat = configFromGrants({
      type: 'specific',
      allPermissions: { view: false, operate: false },
      specificData: [],
    }, [
      { key: 'a', scope: 'all', permission: 'view', instances: [] },
      { key: 'b', scope: 'all', permission: 'operate', instances: [] },
      {
        key: 'c',
        scope: 'specific',
        permission: 'view',
        instances: [{ id: 'web-1', name: 'web-1' }],
      },
      {
        key: 'd',
        scope: 'specific',
        permission: 'operate',
        instances: [{ id: 'web-1', name: 'web-1' }, { id: 'web-2', name: 'web-2' }],
      },
    ]);

    expect(flat.allEnabled).toBe(true);
    expect(flat.allPermissions).toEqual({ view: true, operate: true });
    expect(flat.specificData).toEqual([
      { id: 'web-1', name: 'web-1', ip: undefined, view: true, operate: true },
      { id: 'web-2', name: 'web-2', ip: undefined, view: true, operate: true },
    ]);
    expect(flat).not.toHaveProperty('grants');
    const saved = convertPermissionsForApi(flat);
    expect(saved.map((item) => item.id)).toEqual(['0', 'web-1', 'web-2']);
  });

  it('does not copy an all-instances permission onto specific rows', () => {
    const flat = configFromGrants({
      type: 'specific',
      allPermissions: { view: false, operate: false },
      specificData: [],
    }, [
      { key: 'a', scope: 'all', permission: 'operate', instances: [] },
      {
        key: 'c',
        scope: 'specific',
        permission: 'view',
        instances: [{ id: 'web-1', name: 'web-1' }],
      },
    ]);
    expect(flat.specificData).toEqual([
      { id: 'web-1', name: 'web-1', ip: undefined, view: true, operate: false },
    ]);
  });

  it('combines equal permission groups after confirmation', () => {
    const kept = grantsFromConfig(flattenGrants([
      {
        key: 'a',
        scope: 'specific',
        permission: 'view',
        instances: [{ id: 'A', name: 'A' }, { id: 'B', name: 'B' }],
      },
      {
        key: 'b',
        scope: 'specific',
        permission: 'view',
        instances: [{ id: 'C', name: 'C' }, { id: 'D', name: 'D' }],
      },
      {
        key: 'c',
        scope: 'specific',
        permission: 'operate',
        instances: [{ id: 'E', name: 'E' }],
      },
    ]));
    expect(kept.map((grant) => [grant.key, grant.scope, grant.permission, grant.instances.map((row) => row.id)])).toEqual([
      ['specific-view', 'specific', 'view', ['A', 'B', 'C', 'D']],
      ['specific-operate', 'specific', 'operate', ['E']],
    ]);
  });

  it('keeps the higher permission across overlapping selections', () => {
    const next = upsertGrant([
      {
        key: 'specific-view',
        scope: 'specific',
        permission: 'view',
        instances: [{ id: 'A', name: 'A' }],
      },
    ], {
      key: 'grant-2',
      scope: 'specific',
      permission: 'operate',
      instances: [{ id: 'A', name: 'A' }, { id: 'B', name: 'B' }],
    });
    expect(grantsFromConfig(flattenGrants(next)).map((grant) => [grant.key, grant.permission, grant.instances.map((row) => row.id)])).toEqual([
      ['specific-operate', 'operate', ['A', 'B']],
    ]);
  });

  it('round trips all and overlapping specific selections as flat resource IDs', () => {
    const grants = [
      { key: 'g1', scope: 'all' as const, permission: 'view' as const, instances: [] },
      { key: 'g2', scope: 'specific' as const, permission: 'operate' as const, instances: [{ id: 'A', name: 'A' }, { id: 'B', name: 'B' }] },
      { key: 'g3', scope: 'specific' as const, permission: 'operate' as const, instances: [{ id: 'B', name: 'B' }, { id: 'C', name: 'C' }] },
    ];
    const saved = convertPermissionsForApi(configFromGrants({
      type: 'specific',
      allPermissions: { view: false, operate: false },
      specificData: [],
    }, grants));
    expect(saved).toEqual([
      { id: '0', name: 'All', permission: ['View'] },
      ...['A', 'B', 'C'].map((id) => ({ id, name: id, permission: ['View', 'Operate'] })),
    ]);
    const opened = grantsFromConfig(convertApiDataToFormData(saved));
    expect(opened.map((grant) => grant.key)).toEqual(['all', 'specific-operate']);
    const remaining = opened.filter((grant) => grant.scope === 'all');
    expect(convertPermissionsForApi(configFromGrants(convertApiDataToFormData(saved), remaining)))
      .toEqual([saved[0]]);
  });

  it('allows an explicit downgrade of one selected resource without changing the others', () => {
    const original = convertApiDataToFormData([
      { id: 'A', name: 'A', permission: ['View', 'Operate'] },
      { id: 'B', name: 'B', permission: ['View', 'Operate'] },
      { id: 'C', name: 'C', permission: ['View'] },
    ]);
    const grants = grantsFromConfig(original);
    const edited = upsertGrant(grants, {
      key: 'specific-operate', scope: 'specific', permission: 'operate',
      instances: [{ id: 'A', name: 'A', permission: 'view' }, { id: 'B', name: 'B' }],
    });
    const saved = convertPermissionsForApi(configFromGrants(original, edited));
    expect(saved).toEqual([
      { id: 'C', name: 'C', permission: ['View'] },
      { id: 'A', name: 'A', permission: ['View'] },
      { id: 'B', name: 'B', permission: ['View', 'Operate'] },
    ]);
  });

  it('reopens a flattened legacy rule as one grant per permission', () => {
    const opened = grantsFromConfig(convertApiDataToFormData([
      { id: '0', name: 'All', permission: ['View'] },
      { id: 'web-1', name: 'web-1', permission: ['View'] },
      { id: 'web-2', name: 'web-2', permission: ['View', 'Operate'] },
      { id: '-1', name: 'specific', permission: [] },
    ]));
    expect(opened.map((grant) => [grant.scope, grant.permission, grant.instances.map((row) => row.id)])).toEqual([
      ['all', 'view', []],
      ['specific', 'view', ['web-1']],
      ['specific', 'operate', ['web-2']],
    ]);
  });

  it('saves a type with no grants as no instances', () => {
    const flat = configFromGrants({
      type: 'specific',
      allPermissions: { view: true, operate: false },
      specificData: [],
    }, []);
    expect(convertPermissionsForApi(flat)).toEqual([
      { id: '-1', name: 'specific', permission: [] },
    ]);
  });

  it('refills stored instance names and IPs from the live resource scan', async () => {
    const live = await scanResourceRows(async () => ({
      count: 1,
      items: [{ id: 'host-1', name: 'order-web-01', ip: '10.0.0.8' }],
    }), {
      app: 'cmdb',
      module: 'instances',
      childModule: 'host',
      groupId: '1',
    });

    expect(withLiveResource({ id: 'host-1', name: 'host-1' }, live.get('host-1'))).toEqual({
      id: 'host-1',
      name: 'order-web-01',
      ip: '10.0.0.8',
    });
  });

  it('keeps covered specific grants until the user removes them', () => {
    expect(grantsFromConfig(flattenGrants([
      { key: 'all', scope: 'all', permission: 'view', instances: [] },
      { key: 'specific-view', scope: 'specific', permission: 'view', instances: [{ id: 'A', name: 'A' }] },
      { key: 'specific-operate', scope: 'specific', permission: 'operate', instances: [{ id: 'B', name: 'B' }] },
    ]))).toEqual([
      { key: 'all', scope: 'all', permission: 'view', instances: [] },
      { key: 'specific-view', scope: 'specific', permission: 'view', instances: [{ id: 'A', name: 'A' }] },
      { key: 'specific-operate', scope: 'specific', permission: 'operate', instances: [{ id: 'B', name: 'B' }] },
    ]);
    expect(replaceAllGrant('view')).toEqual([
      { key: 'all', scope: 'all', permission: 'view', instances: [] },
    ]);
  });

  it('changes permission on existing grants without widening the scope', () => {
    expect(setGrantsPermission([
      { key: 'all', scope: 'all', permission: 'operate', instances: [] },
      {
        key: 'picked',
        scope: 'specific',
        permission: 'operate',
        instances: [{ id: 'A', name: 'A', permission: 'operate' }, { id: 'B', name: 'B' }],
      },
    ], 'view')).toEqual([
      { key: 'all', scope: 'all', permission: 'view', instances: [] },
      {
        key: 'picked',
        scope: 'specific',
        permission: 'view',
        instances: [{ id: 'A', name: 'A', permission: 'view' }, { id: 'B', name: 'B', permission: 'view' }],
      },
    ]);
  });

  it('looks up selected ids in batches instead of one long query', async () => {
    const calls: Array<Record<string, unknown>> = [];
    const ids = Array.from({ length: 51 }, (_, index) => `id-${index + 1}`);
    const live = await scanResourceRows(async ({ params }) => {
      calls.push(params);
      const batch = String(params.ids || '').split(',').filter(Boolean);
      return {
        count: batch.length,
        items: batch.map((id) => ({ id, name: id })),
      };
    }, {
      app: 'cmdb',
      module: 'instances',
      childModule: 'host',
      groupId: '1',
      ids,
    });

    expect(calls).toHaveLength(2);
    expect(String(calls[0].ids).split(',')).toHaveLength(50);
    expect(String(calls[1].ids).split(',')).toHaveLength(1);
    expect(live.size).toBe(51);
  });

  it('does not treat a failed id lookup as an empty resource list', async () => {
    await expect(scanResourceRows(async () => ({ result: false, items: undefined }), {
      app: 'cmdb',
      module: 'instances',
      childModule: 'host',
      groupId: '1',
      ids: ['uuid-1'],
    })).rejects.toThrow('resource lookup failed');
  });

  it('lists catalog leaves instead of tab parents', () => {
    expect(listPermissionLeaves(['studio', 'instance'], {
      studio: { name: 'studio', display_name: 'Studio' },
      instance: {
        name: 'instance',
        display_name: 'Instance',
        children: [{
          name: 'host',
          display_name: 'Host',
          children: [{ name: 'linux', display_name: 'Linux' }],
        }],
      },
    })).toEqual([
      { module: 'studio', path: ['studio'], label: 'Studio' },
      { module: 'instance', subModule: 'linux', path: ['instance', 'host', 'linux'], label: 'Instance / Host / Linux' },
    ]);
  });
});
