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
  mergeEffectiveGrants,
  typeGrantSummary,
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

  it('rewrites a legacy name to the instance uuid and keeps a later rename', () => {
    const saved = retargetGrants(
      [{ id: 'web-1', name: 'web-1', view: true, operate: false }],
      [{ id: 'uuid-1', name: 'web-1', ip: '10.0.0.8' }],
    );
    expect(saved).toEqual([
      { id: 'uuid-1', name: 'web-1', view: true, operate: false },
    ]);
    expect(retargetGrants(saved, [{ id: 'uuid-1', name: 'web-renamed' }])).toEqual([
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
    const saved = convertPermissionsForApi(flat);
    expect(saved.find((item) => item.id === '0')?.permission).toEqual(['View', 'Operate']);
    expect(saved.find((item) => item.id === 'web-1')?.permission).toEqual(['View', 'Operate']);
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

  it('reopens a saved rule as one grant per permission', () => {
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

  it('merges the higher permission and keeps the grant scope text', () => {
    const population = [
      { id: 'A', name: '主机 A' },
      { id: 'B', name: '主机 B' },
      { id: 'C', name: '主机 C' },
      { id: 'D', name: '主机 D' },
    ];
    const grants = [
      { key: '1', scope: 'all' as const, permission: 'view' as const, instances: [] },
      {
        key: '2',
        scope: 'specific' as const,
        permission: 'operate' as const,
        instances: [{ id: 'A', name: '主机 A' }, { id: 'B', name: '主机 B' }],
      },
      {
        key: '3',
        scope: 'specific' as const,
        permission: 'view' as const,
        instances: [
          { id: 'B', name: '主机 B' },
          { id: 'C', name: '主机 C' },
          { id: 'E', name: '主机 E' },
        ],
      },
    ];
    const merged = mergeEffectiveGrants(grants, population, {
      allLabel: '全部实例',
      populationComplete: true,
    });

    expect(merged.futurePermission).toBe('view');
    expect(merged.rows.map((row) => [row.id, row.permission, row.missing, row.sources.join('|')])).toEqual([
      ['A', 'operate', false, '全部实例|主机 A、主机 B'],
      ['B', 'operate', false, '全部实例|主机 A、主机 B|主机 B、主机 C、主机 E'],
      ['C', 'view', false, '全部实例|主机 B、主机 C、主机 E'],
      ['D', 'view', false, '全部实例'],
      ['E', 'view', true, '主机 B、主机 C、主机 E'],
    ]);

    const specificOnly = mergeEffectiveGrants([grants[1]], [], {
      allLabel: '全部实例',
      populationComplete: true,
    });
    expect(specificOnly.futurePermission).toBeNull();
    expect(specificOnly.rows.map((row) => [row.id, row.missing])).toEqual([
      ['A', false],
      ['B', false],
    ]);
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
      { module: 'studio', label: 'Studio' },
      { module: 'instance', subModule: 'linux', label: 'Instance / Host / Linux' },
    ]);
  });
});
