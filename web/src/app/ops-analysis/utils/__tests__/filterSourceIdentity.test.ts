import { describe, expect, it } from 'vitest';

import type { UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import {
  datasourceFilterId,
  filterSourceColumn,
  filterSourceMarker,
  groupFiltersForDisplay,
  inheritSplitFilterValues,
  parseDatasourceFilterId,
} from '@/app/ops-analysis/utils/filterSourceIdentity';
import { listFilterTemplateVariables, resolveFilterTemplate } from '@/app/ops-analysis/utils/filterTemplate';
import { normalizeParams } from '@/app/ops-analysis/(pages)/settings/dataSource/operateModalUtils';
import type { ParamItem } from '@/app/ops-analysis/types/dataSource';

const definition = (
  id: string,
  overrides: Partial<UnifiedFilterDefinition> = {},
): UnifiedFilterDefinition => ({
  id,
  key: 'room_id',
  name: '机房',
  type: 'string',
  order: 0,
  enabled: true,
  defaultValue: null,
  ...overrides,
});

const selectConfig = (ref?: string) => ({
  control: 'select' as const,
  optionsSource: {
    type: 'dynamic' as const,
    sourceRef: { type: 'rest_api' as const, value: 'cmdb/rooms' },
    valueField: 'id',
    labelField: 'name',
    ...(ref ? { queryParams: { site: { ref } } } : {}),
  },
});

describe('filter rows split by datasource and merge only when the view config matches', () => {
  const hostId = datasourceFilterId('portable::host', 'room_id', 'string');
  const monitorId = datasourceFilterId('portable::monitor', 'room_id', 'string');

  it('keeps a stable datasource handle in the id and hides the numeric primary key', () => {
    expect(parseDatasourceFilterId(hostId)).toEqual({
      handle: 'portable::host',
      legacyId: 'room_id__string',
    });
    expect(hostId).not.toContain('42');
  });

  it('shows the datasource name, and the path only when two names collide', () => {
    const sources = [
      { name: '主机列表', rest_api: 'cmdb/hosts', portable_key: 'host' },
      { name: '主机列表', rest_api: 'monitor/hosts', portable_key: 'monitor' },
      { name: '监控主机列表', rest_api: 'monitor/list', portable_key: 'solo', is_build_in: false },
    ];
    const rows = [
      definition(hostId),
      definition(monitorId),
      definition(datasourceFilterId('portable::solo', 'room_id', 'string')),
      definition('server_room_id__string', { key: 'server_room_id' }),
    ];
    expect(filterSourceColumn(rows[0], rows, sources, { room: '3D机房', topology: '应用拓扑' })).toEqual({
      label: '主机列表',
      path: 'cmdb/hosts',
    });
    expect(filterSourceColumn(rows[2], rows, sources, { room: '3D机房', topology: '应用拓扑' })).toEqual({
      label: '监控主机列表',
    });
    expect(filterSourceColumn(rows[3], rows, sources, { room: '3D机房', topology: '应用拓扑' }).label).toBe('3D机房');
  });

  it('does not add the path when one datasource contributes two filters', () => {
    const sources = [
      { name: '监控主机列表', rest_api: 'monitor/list', portable_key: 'solo', is_build_in: false },
    ];
    const labels = { room: '3D机房', topology: '应用拓扑' };
    const rows = [
      definition(datasourceFilterId('portable::solo', 'room_id', 'string')),
      definition(datasourceFilterId('portable::solo', 'site_id', 'string'), { key: 'site_id', name: '站点' }),
      definition('server_room_id__string', { key: 'server_room_id' }),
      definition('application_system_id__string', { key: 'application_system_id', name: '应用系统' }),
      definition('application_topology_depth__string', { key: 'application_topology_depth', name: '展开层级' }),
    ];
    expect(filterSourceColumn(rows[0], rows, sources, labels)).toEqual({ label: '监控主机列表' });
    expect(filterSourceColumn(rows[1], rows, sources, labels)).toEqual({ label: '监控主机列表' });
    expect(filterSourceColumn(rows[2], rows, sources, labels)).toEqual({ label: '3D机房' });
    expect(filterSourceColumn(rows[3], rows, sources, labels)).toEqual({ label: '应用拓扑' });
    expect(filterSourceColumn(rows[4], rows, sources, labels)).toEqual({ label: '应用拓扑' });
  });

  it('merges the view bar only when every listed setting matches, including the display name', () => {
    const shared = {
      inputConfig: selectConfig(),
      defaultValue: null,
      name: '机房',
    };
    const same = groupFiltersForDisplay([
      definition(hostId, shared),
      definition(monitorId, shared),
      definition('server_room_id__string', { ...shared, key: 'server_room_id' }),
    ]);
    expect(same).toHaveLength(2);
    expect(same[0].ids).toEqual([hostId, monitorId]);

    const renamed = groupFiltersForDisplay([
      definition(hostId, shared),
      definition(monitorId, { ...shared, name: '机房二' }),
    ]);
    expect(renamed).toHaveLength(2);
  });

  it('treats unset, blank and empty-list defaults as the same empty default', () => {
    const groups = groupFiltersForDisplay([
      definition(hostId, { defaultValue: null }),
      definition(monitorId, { defaultValue: '' }),
      definition(datasourceFilterId('portable::third', 'room_id', 'string'), { defaultValue: [] }),
    ]);
    expect(groups).toHaveLength(1);
  });

  it('still merges dependents when their upstream rows have the same config', () => {
    const hostSite = datasourceFilterId('portable::host', 'site_id', 'string');
    const monitorSite = datasourceFilterId('portable::monitor', 'site_id', 'string');
    const rows = [
      definition(hostSite, { key: 'site_id', name: '站点' }),
      definition(monitorSite, { key: 'site_id', name: '站点' }),
      definition(hostId, { inputConfig: selectConfig(hostSite) }),
      definition(monitorId, { inputConfig: selectConfig(monitorSite) }),
    ];
    const groups = groupFiltersForDisplay(rows);
    expect(groups.find((group) => group.ids.includes(hostId))?.ids).toEqual([hostId, monitorId]);
  });

  it('copies a saved value onto each split row and keeps the old token on the first row', () => {
    const values = inheritSplitFilterValues(
      [{ id: hostId }, { id: monitorId }],
      { 'room_id__string': 'room-1' },
    );
    expect(values[hostId]).toBe('room-1');
    expect(values[monitorId]).toBe('room-1');

    const variables = listFilterTemplateVariables([
      definition(hostId, { order: 0 }),
      definition(monitorId, { order: 1 }),
    ]);
    expect(variables.map((item) => item.token)).toEqual([
      '$room_id$',
      `$room_id:string:${filterSourceMarker(monitorId)}$`,
    ]);
    expect(resolveFilterTemplate('$room_id$', variables.map((item) => item.definition), {
      [hostId]: '一号',
      [monitorId]: '二号',
    }, {
      optionLabelsByFilterId: {},
      timeRangeLabels: {},
      dateRangeLabels: {},
      formatPair: (left, right) => `${left}、${right}`,
      formatMultiSelect: (first, count) => `${first} 等 ${count} 项`,
    })).toBe('一号');
  });
});

describe('datasource save keeps inputConfig', () => {
  it('writes the param control back with the saved value', () => {
    const params: ParamItem[] = [{
      name: 'instance_ids',
      alias_name: '实例',
      type: 'string',
      filterType: 'params',
      value: '',
      required: true,
      inputConfig: { control: 'select', multiple: true, optionsSource: { type: 'static', staticItems: [] } },
    }];
    expect(normalizeParams(params)[0].inputConfig).toEqual(params[0].inputConfig);
    expect(normalizeParams(params)[0].required).toBe(true);
  });
});
