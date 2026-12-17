import React from 'react';
import { cleanup, fireEvent, render, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

import {
  buildFiltersFromDashboardLayout,
  syncDashboardLayoutFilterBindings,
} from '@/app/ops-analysis/(pages)/view/dashBoard/hooks/useDashboardLayoutSync';
import { buildFiltersFromScreenItems } from '@/app/ops-analysis/(pages)/view/screen/utils/layoutUtils';
import FilterBindingPanel from '@/app/ops-analysis/components/unifiedFilter/filterBindingPanel';
import { computePreviewDefinitions } from '@/app/ops-analysis/components/widgetConfig/utils/widgetConfigFormState';
import { toComposedValueConfig } from '@/app/ops-analysis/composedLineBar/config';
import {
  APPLICATION_TOPOLOGY_DEPTH_FILTER_ID,
  APPLICATION_TOPOLOGY_FILTER_ID,
} from '@/app/ops-analysis/utils/applicationTopologyCanvasFilter';
import { ROOM3D_FILTER_ID } from '@/app/ops-analysis/utils/room3DScreenFilter';
import { buildDefaultFilterBindings } from '@/app/ops-analysis/utils/widgetDataTransform';
import type {
  DashboardLayoutItem,
  FilterBindings,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem, ParamItem } from '@/app/ops-analysis/types/dataSource';
import type { DataVariable } from '@/app/ops-analysis/utils/dataVariable';
import type { ScreenViewSets } from '@/app/ops-analysis/types/screen';
import {
  datasourceFilterId,
  datasourceSourceHandle,
} from '@/app/ops-analysis/utils/filterSourceIdentity';
import { matchFilterDefinitionForParam } from '@/app/ops-analysis/utils/scanUnifiedFilterParams';

const LEGACY_ID = 'instance_ids__string';

const hostParam: ParamItem = {
  name: 'instance_ids',
  alias_name: '主机',
  type: 'string',
  filterType: 'filter',
  value: null,
};

const organizationParam: ParamItem = {
  name: 'organization',
  alias_name: '组织',
  type: 'string',
  filterType: 'filter',
  value: null,
};

const roomParam: ParamItem = {
  name: 'server_room_id',
  alias_name: '机房',
  type: 'string',
  filterType: 'filter',
  value: null,
};

const source = (
  id: number,
  name: string,
  portableKey: string,
  params: ParamItem[] = [hostParam],
): DatasourceItem => ({
  id,
  name,
  rest_api: name,
  desc: '',
  params,
  chart_type: ['line'],
  namespaces: [],
  portable_key: portableKey,
  is_build_in: false,
} as DatasourceItem);

const hostSource = source(7, '主机关键指标', 'host_metrics');
const otherSource = source(8, '另一数据源', 'other_metrics');
const HOST_HANDLE = datasourceSourceHandle(hostSource)!;
const OTHER_HANDLE = datasourceSourceHandle(otherSource)!;
const HOST_SPLIT_ID = datasourceFilterId(HOST_HANDLE, 'instance_ids', 'string');
const OTHER_SPLIT_ID = datasourceFilterId(OTHER_HANDLE, 'instance_ids', 'string');

const widget = (
  id: string,
  dataSource: number,
  bindings: FilterBindings | undefined,
  params: ParamItem[] = [hostParam],
): DashboardLayoutItem => ({
  i: id,
  x: 0,
  y: 0,
  w: 4,
  h: 4,
  name: id,
  valueConfig: {
    chartType: 'line',
    dataSource,
    dataSourceParams: params,
    ...(bindings ? { filterBindings: bindings } : {}),
  },
});

const publish = (
  layout: DashboardLayoutItem[],
  previous: UnifiedFilterDefinition[] = [],
  dataSources: DatasourceItem[] = [hostSource],
  dataVariables: DataVariable[] = [],
) => {
  const definitions = buildFiltersFromDashboardLayout({
    layout,
    previousDefinitions: previous,
    dataSources,
    dataVariables,
  });
  const synced = syncDashboardLayoutFilterBindings(layout, definitions, dataSources);
  return { definitions, synced };
};

const hostRow = (definitions: UnifiedFilterDefinition[]) =>
  definitions.find((item) => item.key === 'instance_ids' && item.id === HOST_SPLIT_ID);

const bindingsOf = (item: DashboardLayoutItem) =>
  'valueConfig' in item ? item.valueConfig?.filterBindings : undefined;

const switchInRow = (view: ReturnType<typeof render>, label: string) => {
  const row = view.getByText(label).closest('.justify-between');
  if (!row) throw new Error(`missing row for ${label}`);
  return within(row as HTMLElement).getByRole('switch');
};

const isSwitchDisabled = (toggle: HTMLElement) =>
  toggle.hasAttribute('disabled') || toggle.getAttribute('aria-disabled') === 'true';

afterEach(() => {
  cleanup();
});

describe('主机关键指标筛选联动', () => {
  it('打开配置时临时补的旧行带不上数据源身份', () => {
    const preview = computePreviewDefinitions([], hostSource);
    const added = preview.find((item) => item.key === 'instance_ids');
    expect(added).toMatchObject({ id: LEGACY_ID, enabled: true, name: '主机' });
    expect(matchFilterDefinitionForParam(preview, hostParam)).toMatchObject({ id: LEGACY_ID });
    expect(matchFilterDefinitionForParam(preview, hostParam, HOST_HANDLE)).toBeUndefined();
  });

  it('全局筛选没有主机行时，联动开关可以打开，保存后出现拆开的行', () => {
    const preview = computePreviewDefinitions([], hostSource);
    const onChange = vi.fn();
    const view = render(
      <FilterBindingPanel
        definitions={preview}
        dataSourceParams={[hostParam]}
        filterBindings={{ [LEGACY_ID]: false }}
        sourceHandle={HOST_HANDLE}
        onChange={onChange}
      />,
    );
    expect(view.queryByText('dashboard.filterDisabled')).toBeNull();
    const toggle = view.getByRole('switch');
    expect(toggle.hasAttribute('disabled') || toggle.getAttribute('aria-disabled') === 'true').toBe(false);
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(toggle);
    expect(onChange).toHaveBeenCalledTimes(1);
    const turnedOn = onChange.mock.calls[0][0] as FilterBindings;
    expect(turnedOn[LEGACY_ID] === true || turnedOn[HOST_SPLIT_ID] === true).toBe(true);

    const saved = publish([widget('主机关键指标', hostSource.id, turnedOn)]);
    const row = hostRow(saved.definitions);
    expect(row).toMatchObject({ id: HOST_SPLIT_ID, key: 'instance_ids', name: '主机', enabled: true });
    expect(saved.definitions.some((item) => item.id === LEGACY_ID)).toBe(false);
    const stored = bindingsOf(saved.synced[0]);
    expect(stored?.[HOST_SPLIT_ID] !== false || stored?.[LEGACY_ID] !== false).toBe(true);

    cleanup();
    const reopen = render(
      <FilterBindingPanel
        definitions={saved.definitions}
        dataSourceParams={[hostParam]}
        filterBindings={stored || {}}
        sourceHandle={HOST_HANDLE}
        onChange={onChange}
      />,
    );
    fireEvent.click(reopen.getByRole('switch'));
    const turnedOff = onChange.mock.calls.at(-1)?.[0] as FilterBindings;
    expect(turnedOff[HOST_SPLIT_ID] === false || turnedOff[LEGACY_ID] === false).toBe(true);
    const removed = publish([widget('主机关键指标', hostSource.id, turnedOff)]);
    expect(hostRow(removed.definitions)).toBeUndefined();
    expect(removed.definitions.some((item) => item.key === 'instance_ids')).toBe(false);
  });

  it('同一数据源仍有别的组件跟随时，关掉这一个不会删行', () => {
    const kept = publish([
      widget('主机关键指标', hostSource.id, { [LEGACY_ID]: false }),
      widget('另一张图', hostSource.id, { [LEGACY_ID]: true }),
    ]);
    expect(hostRow(kept.definitions)?.id).toBe(HOST_SPLIT_ID);
    expect(kept.definitions.filter((item) => item.key === 'instance_ids')).toHaveLength(1);
  });

  it('别的数据源已有同名行时，这一源的开关仍能打开并另起一行', () => {
    const otherRow: UnifiedFilterDefinition = {
      id: OTHER_SPLIT_ID,
      key: 'instance_ids',
      name: '主机',
      type: 'string',
      enabled: true,
      order: 0,
      defaultValue: null,
    };
    const preview = computePreviewDefinitions([otherRow], hostSource);
    expect(preview.some((item) => item.id === LEGACY_ID)).toBe(false);
    const onChange = vi.fn();
    const view = render(
      <FilterBindingPanel
        definitions={preview}
        dataSourceParams={[hostParam]}
        filterBindings={{ [LEGACY_ID]: false }}
        sourceHandle={HOST_HANDLE}
        onChange={onChange}
      />,
    );
    fireEvent.click(view.getByRole('switch'));
    const turnedOn = onChange.mock.calls[0][0] as FilterBindings;
    const saved = publish(
      [
        widget('另一组件', otherSource.id, { [OTHER_SPLIT_ID]: true }),
        widget('主机关键指标', hostSource.id, turnedOn),
      ],
      [otherRow],
      [hostSource, otherSource],
    );
    expect(saved.definitions.map((item) => item.id).sort()).toEqual(
      [HOST_SPLIT_ID, OTHER_SPLIT_ID].sort(),
    );
  });

  it('不同数据源的同名筛选保持两行', () => {
    const split = publish(
      [
        widget('主机关键指标', hostSource.id, { [LEGACY_ID]: true }),
        widget('另一组件', otherSource.id, { [LEGACY_ID]: true }),
      ],
      [],
      [hostSource, otherSource],
    );
    expect(split.definitions.map((item) => item.id).sort()).toEqual(
      [HOST_SPLIT_ID, OTHER_SPLIT_ID].sort(),
    );
  });

  it('全局筛选行存在但启用被关掉时，开关仍然禁用', () => {
    const disabled: UnifiedFilterDefinition = {
      id: HOST_SPLIT_ID,
      key: 'instance_ids',
      name: '主机',
      type: 'string',
      enabled: false,
      order: 0,
      defaultValue: null,
    };
    const onChange = vi.fn();
    const view = render(
      <FilterBindingPanel
        definitions={computePreviewDefinitions([disabled], hostSource)}
        dataSourceParams={[hostParam]}
        filterBindings={{ [HOST_SPLIT_ID]: true }}
        sourceHandle={HOST_HANDLE}
        onChange={onChange}
      />,
    );
    const toggle = view.getByRole('switch');
    expect(view.getByText('dashboard.filterDisabled')).toBeTruthy();
    expect(toggle.hasAttribute('disabled') || toggle.getAttribute('aria-disabled') === 'true').toBe(true);
    fireEvent.click(toggle);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('还没拆开的旧行被关掉启用时，开关仍然禁用', () => {
    const disabled: UnifiedFilterDefinition = {
      id: LEGACY_ID,
      key: 'instance_ids',
      name: '主机',
      type: 'string',
      enabled: false,
      order: 0,
      defaultValue: null,
    };
    const onChange = vi.fn();
    const view = render(
      <FilterBindingPanel
        definitions={[disabled]}
        dataSourceParams={[hostParam]}
        filterBindings={{ [LEGACY_ID]: true }}
        sourceHandle={HOST_HANDLE}
        onChange={onChange}
      />,
    );
    const toggle = view.getByRole('switch');
    expect(toggle.hasAttribute('disabled') || toggle.getAttribute('aria-disabled') === 'true').toBe(true);
    fireEvent.click(toggle);
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe('组合图和数据变量的同一把锁', () => {
  it('组合图某个数据源没有对应行时，开关可以打开，保存后只出现这一源的行', () => {
    const composed = toComposedValueConfig({
      sources: [
        {
          chartType: 'line',
          dataSource: hostSource.id,
          dataSourceParams: [hostParam],
          filterBindings: { [LEGACY_ID]: false },
          dimensionField: 'day',
          valueField: 'cpu',
          mergeTitle: '主机',
          x: 0,
          y: 0,
          w: 6,
          h: 4,
          groupId: null,
        },
        {
          chartType: 'bar',
          dataSource: otherSource.id,
          dataSourceParams: [{
            name: 'region',
            alias_name: '区域',
            type: 'string',
            filterType: 'filter',
            value: null,
          }],
          filterBindings: { region__string: false },
          dimensionField: 'day',
          valueField: 'n',
          mergeTitle: '区域',
          x: 6,
          y: 0,
          w: 6,
          h: 4,
          groupId: null,
        },
      ],
    });
    expect(composed.ok).toBe(true);
    if (!composed.ok) return;
    const preview = computePreviewDefinitions([], hostSource);
    const onChange = vi.fn();
    const view = render(
      <FilterBindingPanel
        definitions={preview}
        dataSourceParams={hostSource.params}
        filterBindings={{ [LEGACY_ID]: false }}
        sourceHandle={HOST_HANDLE}
        onChange={onChange}
      />,
    );
    fireEvent.click(view.getByRole('switch'));
    const turnedOn = onChange.mock.calls[0][0] as FilterBindings;
    const next = toComposedValueConfig({
      sources: [
        { ...composed.valueConfig.sources[0], filterBindings: turnedOn },
        composed.valueConfig.sources[1],
      ],
    });
    expect(next.ok).toBe(true);
    if (!next.ok) return;
    const saved = publish(
      [{
        i: '组合图',
        x: 0,
        y: 0,
        w: 8,
        h: 6,
        name: '组合图',
        valueConfig: next.valueConfig,
      }],
      [],
      [hostSource, otherSource],
    );
    expect(hostRow(saved.definitions)?.id).toBe(HOST_SPLIT_ID);
    expect(saved.definitions.some((item) => item.key === 'region')).toBe(false);
    expect(saved.definitions.some((item) => item.id === OTHER_SPLIT_ID)).toBe(false);
  });

  it('数据变量在全局筛选没有这一行时可以打开，保存后出现，关掉后消失', () => {
    const unrelated: UnifiedFilterDefinition = {
      id: 'organization__string',
      key: 'organization',
      name: '组织',
      type: 'string',
      enabled: true,
      order: 0,
      defaultValue: null,
    };
    const onChange = vi.fn();
    const view = render(
      <FilterBindingPanel
        definitions={[unrelated]}
        dataSourceParams={[hostParam]}
        filterBindings={{ [LEGACY_ID]: false }}
        sourceHandle={HOST_HANDLE}
        onChange={onChange}
      />,
    );
    expect(view.queryByText('dashboard.filterDisabled')).toBeNull();
    fireEvent.click(view.getByRole('switch'));
    const turnedOn = onChange.mock.calls[0][0] as FilterBindings;
    const variable = (bindings: FilterBindings): DataVariable => ({
      id: 'var-hosts',
      name: '主机列表',
      dataSourceId: hostSource.id,
      valueField: 'name',
      params: {},
      filterBindings: bindings,
    });
    const appeared = publish([], [], [hostSource], [variable(turnedOn)]);
    expect(hostRow(appeared.definitions)?.id).toBe(HOST_SPLIT_ID);

    cleanup();
    const close = vi.fn();
    const again = render(
      <FilterBindingPanel
        definitions={appeared.definitions}
        dataSourceParams={[hostParam]}
        filterBindings={turnedOn}
        sourceHandle={HOST_HANDLE}
        onChange={close}
      />,
    );
    fireEvent.click(again.getByRole('switch'));
    const turnedOff = close.mock.calls[0][0] as FilterBindings;
    const gone = publish([], appeared.definitions, [hostSource], [variable(turnedOff)]);
    expect(hostRow(gone.definitions)).toBeUndefined();
  });
});

describe('关掉后再打开仍保持关闭', () => {
  const metrics = source(7, '主机资源使用率Top10', 'host_top10', [hostParam, organizationParam]);
  const handle = datasourceSourceHandle(metrics)!;
  const orgId = datasourceFilterId(handle, 'organization', 'string');
  const hostId = datasourceFilterId(handle, 'instance_ids', 'string');
  const orgRow: UnifiedFilterDefinition = {
    id: orgId,
    key: 'organization',
    name: '组织',
    type: 'string',
    enabled: true,
    order: 0,
    defaultValue: null,
  };

  it('组织行还在时，已保存的主机 false 不会在打开配置时被丢掉', () => {
    const preview = computePreviewDefinitions([orgRow], metrics);
    const opened = buildDefaultFilterBindings(
      [hostParam, organizationParam],
      preview,
      { [LEGACY_ID]: false, [orgId]: true },
      handle,
    );
    expect(opened?.[LEGACY_ID]).toBe(false);
    expect(opened?.[orgId]).toBe(true);
    expect(opened?.[hostId]).not.toBe(false);

    const view = render(
      <FilterBindingPanel
        definitions={preview}
        dataSourceParams={[hostParam, organizationParam]}
        filterBindings={opened || {}}
        sourceHandle={handle}
        onChange={vi.fn()}
      />,
    );
    expect(switchInRow(view, '主机').getAttribute('aria-checked')).toBe('false');
    expect(switchInRow(view, '组织').getAttribute('aria-checked')).toBe('true');
    expect(isSwitchDisabled(switchInRow(view, '主机'))).toBe(false);
  });

  it('主机行还在时，关掉组织后再打开仍然是关闭，再打开并保存会把组织行加回来', () => {
    const hostRowDef: UnifiedFilterDefinition = {
      id: hostId,
      key: 'instance_ids',
      name: '主机',
      type: 'string',
      enabled: true,
      order: 0,
      defaultValue: null,
    };
    const preview = computePreviewDefinitions([hostRowDef], metrics);
    const opened = buildDefaultFilterBindings(
      [hostParam, organizationParam],
      preview,
      { [hostId]: true, organization__string: false },
      handle,
    );
    expect(opened?.organization__string === false || opened?.[datasourceFilterId(handle, 'organization', 'string')] === false).toBe(true);

    const onChange = vi.fn();
    const view = render(
      <FilterBindingPanel
        definitions={preview}
        dataSourceParams={[hostParam, organizationParam]}
        filterBindings={opened || {}}
        sourceHandle={handle}
        onChange={onChange}
      />,
    );
    const orgSwitch = switchInRow(view, '组织');
    expect(orgSwitch.getAttribute('aria-checked')).toBe('false');
    expect(isSwitchDisabled(orgSwitch)).toBe(false);
    fireEvent.click(orgSwitch);
    const turnedOn = onChange.mock.calls[0][0] as FilterBindings;
    const orgSplit = datasourceFilterId(handle, 'organization', 'string');
    expect(turnedOn[orgSplit] === true || turnedOn.organization__string === true).toBe(true);

    const saved = publish(
      [widget('主机关键指标', metrics.id, turnedOn, [hostParam, organizationParam])],
      [hostRowDef],
      [metrics],
    );
    expect(saved.definitions.some((item) => item.id === orgSplit)).toBe(true);
    expect(saved.definitions.filter((item) => item.key === 'organization')).toHaveLength(1);
  });

  it('从来没有明确关掉的参数不会被写成关闭', () => {
    const preview = computePreviewDefinitions([orgRow], metrics);
    const opened = buildDefaultFilterBindings(
      [hostParam, organizationParam],
      preview,
      { [orgId]: true },
      handle,
    );
    expect(opened?.[LEGACY_ID]).not.toBe(false);
    expect(opened?.[hostId]).not.toBe(false);
    const view = render(
      <FilterBindingPanel
        definitions={preview}
        dataSourceParams={[hostParam, organizationParam]}
        filterBindings={opened || {}}
        sourceHandle={handle}
        onChange={vi.fn()}
      />,
    );
    expect(switchInRow(view, '主机').getAttribute('aria-checked')).toBe('true');
  });
});

describe('场景筛选不充当数据源自己的行', () => {
  const cabinet = source(9, '机房机柜容量', 'room_cabinet', [roomParam]);
  const handle = datasourceSourceHandle(cabinet)!;
  const roomSplitId = datasourceFilterId(handle, 'server_room_id', 'string');
  const scene = (
    enabled: boolean,
  ): UnifiedFilterDefinition => ({
    id: ROOM3D_FILTER_ID,
    key: 'server_room_id',
    name: '机房',
    type: 'string',
    enabled,
    order: 0,
    defaultValue: null,
  });

  it('场景行启用且自己的拆开绑定是关闭时，开关显示关闭，打开后写出自己的拆开 id', () => {
    const definitions = computePreviewDefinitions([scene(true)], cabinet);
    const onChange = vi.fn();
    const view = render(
      <FilterBindingPanel
        definitions={definitions}
        dataSourceParams={[roomParam]}
        filterBindings={{ [roomSplitId]: false }}
        sourceHandle={handle}
        onChange={onChange}
      />,
    );
    const toggle = view.getByRole('switch');
    expect(view.queryByText('dashboard.filterDisabled')).toBeNull();
    expect(isSwitchDisabled(toggle)).toBe(false);
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(toggle);
    const turnedOn = onChange.mock.calls[0][0] as FilterBindings;
    expect(turnedOn[roomSplitId]).toBe(true);
    expect(turnedOn[ROOM3D_FILTER_ID]).not.toBe(false);

    const viewSets = {
      viewport: { width: 1920, height: 1080, adapter: 'fill' },
      decorations: {},
      items: [
        {
          id: 'room',
          type: 'widget' as const,
          chartType: 'room3D' as const,
          title: '机房',
          x: 0,
          y: 0,
          w: 200,
          h: 120,
          zIndex: 1,
          valueConfig: { chartType: 'room3D' as const, sceneWidgetType: 'room3D' as const },
        },
        {
          id: 'cabinet',
          type: 'widget' as const,
          chartType: 'line' as const,
          title: '机房机柜容量',
          x: 0,
          y: 120,
          w: 200,
          h: 120,
          zIndex: 2,
          valueConfig: {
            chartType: 'line' as const,
            dataSource: cabinet.id,
            dataSourceParams: [roomParam],
            filterBindings: turnedOn,
          },
        },
      ],
    } as ScreenViewSets;
    const filters = buildFiltersFromScreenItems({
      viewSets,
      previousDefinitions: [scene(true)],
      dataSources: [cabinet],
    });
    const ids = filters.map((item) => item.id);
    expect(ids).toContain(ROOM3D_FILTER_ID);
    expect(ids).toContain(roomSplitId);
    expect(ids).not.toContain(APPLICATION_TOPOLOGY_FILTER_ID);
  });

  it('场景筛选启用被关掉时，图表自己的机房开关仍可拨', () => {
    const definitions = [
      scene(false),
      {
        id: APPLICATION_TOPOLOGY_FILTER_ID,
        key: 'application_system_id',
        name: '应用系统',
        type: 'string' as const,
        enabled: false,
        order: 1,
        defaultValue: null,
      },
      {
        id: APPLICATION_TOPOLOGY_DEPTH_FILTER_ID,
        key: 'application_topology_depth',
        name: '展开层级',
        type: 'string' as const,
        enabled: false,
        order: 2,
        defaultValue: null,
      },
    ];
    const view = render(
      <FilterBindingPanel
        definitions={computePreviewDefinitions(definitions, cabinet)}
        dataSourceParams={[roomParam]}
        filterBindings={{}}
        sourceHandle={handle}
        onChange={vi.fn()}
      />,
    );
    const toggle = view.getByRole('switch');
    expect(view.queryByText('dashboard.filterDisabled')).toBeNull();
    expect(isSwitchDisabled(toggle)).toBe(false);
    expect(toggle.getAttribute('aria-checked')).toBe('true');
  });
});

describe('场景筛选身份', () => {
  it('打开主机联动后，3D 机房和应用拓扑仍用旧 id', () => {
    const viewSets = {
      viewport: { width: 1920, height: 1080, adapter: 'fill' },
      decorations: {},
      items: [
        {
          id: 'room',
          type: 'widget' as const,
          chartType: 'room3D' as const,
          title: '机房',
          x: 0,
          y: 0,
          w: 200,
          h: 120,
          zIndex: 1,
          valueConfig: { chartType: 'room3D' as const, sceneWidgetType: 'room3D' as const },
        },
        {
          id: 'topology',
          type: 'widget' as const,
          chartType: 'applicationTopology' as const,
          title: '拓扑',
          x: 0,
          y: 120,
          w: 200,
          h: 120,
          zIndex: 2,
          valueConfig: { chartType: 'applicationTopology' as const, sceneWidgetType: 'applicationTopology' as const },
        },
        {
          id: 'hosts',
          type: 'widget' as const,
          chartType: 'line' as const,
          title: '主机关键指标',
          x: 0,
          y: 240,
          w: 200,
          h: 120,
          zIndex: 3,
          valueConfig: {
            chartType: 'line' as const,
            dataSource: hostSource.id,
            dataSourceParams: [hostParam],
            filterBindings: { [LEGACY_ID]: true },
          },
        },
      ],
    } as ScreenViewSets;
    const filters = buildFiltersFromScreenItems({
      viewSets,
      previousDefinitions: [],
      dataSources: [hostSource],
    });
    const ids = filters.map((item) => item.id);
    expect(ids).toContain('server_room_id__string');
    expect(ids).toContain('application_system_id__string');
    expect(ids).toContain('application_topology_depth__string');
    expect(ids).toContain(HOST_SPLIT_ID);
    expect(ids.filter((id) => id.startsWith('@ds:'))).toEqual([HOST_SPLIT_ID]);
  });
});
