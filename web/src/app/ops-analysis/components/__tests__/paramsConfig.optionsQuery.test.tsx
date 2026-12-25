import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { Form } from 'antd';

import DataSourceParamsConfig from '@/app/ops-analysis/components/paramsConfig';
import { DataVariableRuntimeProvider } from '@/app/ops-analysis/context/dataVariableRuntime';
import type { UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem, ParamItem } from '@/app/ops-analysis/types/dataSource';
import { reconcileComponentParamValue } from '@/app/ops-analysis/utils/componentParamSwitch';

const { getSourceDataByApiId } = vi.hoisted(() => ({
  getSourceDataByApiId: vi.fn(),
}));

vi.mock('@/app/ops-analysis/api/dataSource', () => ({
  useDataSourceApi: () => ({
    getDataSourceList: vi.fn(async () => []),
    getSourceDataByApiId,
  }),
}));

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: () => ({
      matches: false,
      media: '',
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => {
      if (key === 'paramInput.dynamic.upstreamRequired') return '请先选择上游';
      if (key === 'paramInput.dynamic.invalidUpstream') return '查询入参无法对应到唯一的上游筛选';
      if (key === 'paramInput.editButton') return '配置选项';
      return key;
    },
  }),
}));

afterEach(() => {
  cleanup();
  getSourceDataByApiId.mockReset();
});

const regionParam: ParamItem = {
  name: 'cloud_region_ids',
  alias_name: '地域',
  type: 'string',
  filterType: 'params',
  value: null,
};

const zoneParam: ParamItem = {
  name: 'zone_id',
  alias_name: '可用区',
  type: 'string',
  filterType: 'params',
  value: null,
  inputConfig: {
    control: 'select',
    optionsSource: {
      type: 'dynamic',
      sourceId: 9,
      valueField: 'id',
      labelField: 'name',
      queryParams: { region_id: { ref: 'cloud_region_ids' } },
    },
  },
};

const dataSource = {
  id: 7,
  name: 'zones',
  params: [regionParam, zoneParam],
} as DatasourceItem;

const siteFilter: UnifiedFilterDefinition = {
  id: 'site_id__string',
  key: 'site_id',
  name: '机房',
  type: 'string',
  defaultValue: null,
  order: 0,
  enabled: true,
};

const followedSource = {
  id: 8,
  name: 'devices',
  params: [
    {
      name: 'site_id',
      alias_name: '机房',
      type: 'string',
      filterType: 'filter',
      value: 'local-room',
    },
    {
      name: 'device_id',
      alias_name: '设备',
      type: 'string',
      filterType: 'params',
      value: null,
      inputConfig: {
        control: 'select',
        optionsSource: {
          type: 'dynamic',
          sourceId: 12,
          valueField: 'id',
          labelField: 'name',
          queryParams: { room_id: { ref: 'site_id' } },
        },
      },
    },
  ],
} as DatasourceItem;

const QueryForm = ({
  source,
  initialParams,
  globalFilters = [],
  filterBindings,
  globalFilterValues,
  reconcile = false,
}: {
  source: DatasourceItem;
  initialParams: Record<string, unknown>;
  globalFilters?: UnifiedFilterDefinition[];
  filterBindings?: Record<string, boolean>;
  globalFilterValues?: Record<string, unknown>;
  reconcile?: boolean;
}) => {
  const [form] = Form.useForm();
  return (
    <Form form={form} initialValues={{ params: initialParams }}>
      <DataSourceParamsConfig
        selectedDataSource={source}
        includeFilterTypes={['params', 'fixed']}
        globalFilters={globalFilters}
        filterBindings={filterBindings}
        globalFilterValues={globalFilterValues as never}
        onParamOptionsResolved={reconcile ? (param, options) => {
          const current = form.getFieldValue(['params', param.name]);
          const next = reconcileComponentParamValue(current, options);
          if (next !== current) {
            form.setFieldValue(['params', param.name], next);
          }
        } : undefined}
      />
      <Form.Item shouldUpdate noStyle>
        {() => (
          <pre data-testid="form-params">{JSON.stringify(form.getFieldsValue(true)?.params ?? {})}</pre>
        )}
      </Form.Item>
    </Form>
  );
};

const regionInput = () => screen.getByRole('textbox');

describe('DataSourceParamsConfig options query', () => {
  it('blocks an empty upstream component param and reloads when it changes', async () => {
    getSourceDataByApiId.mockResolvedValue({
      data: [{ id: 'zone-1', name: '可用区1' }],
      warnings: [],
    });
    const view = render(
      <QueryForm source={dataSource} initialParams={{ cloud_region_ids: null, zone_id: null }} globalFilters={[]} />,
    );

    expect(await screen.findByText('请先选择上游')).not.toBeNull();
    expect(getSourceDataByApiId).not.toHaveBeenCalled();

    fireEvent.change(regionInput(), { target: { value: 'east' } });
    await waitFor(() => {
      expect(getSourceDataByApiId).toHaveBeenCalledWith(9, { region_id: 'east' }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    });

    getSourceDataByApiId.mockClear();
    fireEvent.change(regionInput(), { target: { value: 'west' } });
    await waitFor(() => {
      expect(getSourceDataByApiId).toHaveBeenCalledWith(9, { region_id: 'west' }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    });
    view.unmount();
  });

  it('follows a canvas filter when the binding key is absent and uses the form value when unbound', async () => {
    getSourceDataByApiId.mockResolvedValue({
      data: [{ id: 'dev-1', name: '设备1' }],
      warnings: [],
    });
    const view = render(
      <QueryForm
        source={followedSource}
        initialParams={{ site_id: 'typed-room', device_id: null }}
        globalFilters={[siteFilter]}
        filterBindings={{}}
        globalFilterValues={{ [siteFilter.id]: 'canvas-room' }}
      />,
    );
    await waitFor(() => {
      expect(getSourceDataByApiId).toHaveBeenCalledWith(12, { room_id: 'canvas-room' }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    });
    view.unmount();

    getSourceDataByApiId.mockClear();
    render(
      <QueryForm
        source={followedSource}
        initialParams={{ site_id: 'typed-room', device_id: null }}
        globalFilters={[siteFilter]}
        filterBindings={{ [siteFilter.id]: false }}
        globalFilterValues={{ [siteFilter.id]: 'canvas-room' }}
      />,
    );
    await waitFor(() => {
      expect(getSourceDataByApiId).toHaveBeenCalledWith(12, { room_id: 'typed-room' }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    });
  });

  it('keeps a still-valid value and clears an invalid one without selecting the first option', async () => {
    getSourceDataByApiId.mockImplementation(async (_id: number, params?: { region_id?: string }) => ({
      data: params?.region_id === 'east'
        ? [{ id: 'zone-keep', name: '保留' }, { id: 'zone-new', name: '新的' }]
        : [{ id: 'zone-new', name: '新的' }],
      warnings: [],
    }));
    render(
      <QueryForm
        source={dataSource}
        initialParams={{ cloud_region_ids: 'east', zone_id: 'zone-keep' }}
        globalFilters={[]}
        reconcile
      />,
    );

    await waitFor(() => {
      const params = JSON.parse(screen.getByTestId('form-params').textContent || '{}') as Record<string, unknown>;
      expect(params.zone_id).toBe('zone-keep');
    });
    expect(screen.queryByText('新的')).toBeNull();

    fireEvent.change(regionInput(), { target: { value: 'west' } });
    await waitFor(() => {
      const params = JSON.parse(screen.getByTestId('form-params').textContent || '{}') as Record<string, unknown>;
      expect(params.zone_id).toBeNull();
    });
    expect(screen.queryByText('新的')).toBeNull();
    expect(screen.queryByText('保留')).toBeNull();
  });

  it('keeps a stale value while options are loading and when the list is empty', async () => {
    let finish: (value: { data: unknown[]; warnings: string[] }) => void = () => undefined;
    getSourceDataByApiId.mockImplementation(() => new Promise((resolve) => {
      finish = resolve;
    }));
    render(
      <QueryForm
        source={dataSource}
        initialParams={{ cloud_region_ids: 'east', zone_id: 'zone-stale' }}
        globalFilters={[]}
        reconcile
      />,
    );

    const readZone = () => JSON.parse(screen.getByTestId('form-params').textContent || '{}') as Record<string, unknown>;
    expect(readZone().zone_id).toBe('zone-stale');
    await waitFor(() => {
      expect(getSourceDataByApiId).toHaveBeenCalled();
    });

    finish({ data: [], warnings: [] });
    await waitFor(() => {
      expect(getSourceDataByApiId).toHaveBeenCalled();
    });
    expect(readZone().zone_id).toBe('zone-stale');
  });

  it('keeps a stale value when the upstream is empty and does not query downstream options', async () => {
    render(
      <QueryForm
        source={dataSource}
        initialParams={{ cloud_region_ids: null, zone_id: 'zone-stale' }}
        globalFilters={[]}
        reconcile
      />,
    );

    expect(await screen.findByText('请先选择上游')).not.toBeNull();
    const params = JSON.parse(screen.getByTestId('form-params').textContent || '{}') as Record<string, unknown>;
    expect(params.zone_id).toBe('zone-stale');
    expect(getSourceDataByApiId).not.toHaveBeenCalled();
  });

  it('debounces a multiline upstream and blocks as soon as it is cleared', async () => {
    vi.useFakeTimers();
    getSourceDataByApiId.mockResolvedValue({
      data: [{ id: 'rack-1', name: '机柜1' }],
      warnings: [],
    });
    const source = {
      id: 11,
      name: 'racks',
      params: [
        {
          name: 'query',
          alias_name: '查询',
          type: 'string',
          filterType: 'params',
          value: null,
        },
        {
          name: 'rack_id',
          alias_name: '机柜',
          type: 'string',
          filterType: 'params',
          value: null,
          inputConfig: {
            control: 'select',
            optionsSource: {
              type: 'dynamic',
              sourceId: 15,
              valueField: 'id',
              labelField: 'name',
              queryParams: { keyword: { ref: 'query' } },
            },
          },
        },
      ],
    } as DatasourceItem;

    try {
      render(
        <QueryForm
          source={source}
          initialParams={{ query: '', rack_id: null }}
          globalFilters={[]}
        />,
      );
      expect(screen.getByText('请先选择上游')).not.toBeNull();
      const query = screen.getByRole('textbox');
      fireEvent.change(query, { target: { value: '机' } });
      fireEvent.change(query, { target: { value: '机柜' } });
      expect(query).toHaveProperty('value', '机柜');
      expect(getSourceDataByApiId).not.toHaveBeenCalled();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(299);
      });
      expect(getSourceDataByApiId).not.toHaveBeenCalled();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
      });
      expect(getSourceDataByApiId).toHaveBeenCalledTimes(1);
      expect(getSourceDataByApiId).toHaveBeenCalledWith(15, { keyword: '机柜' }, expect.objectContaining({ signal: expect.any(AbortSignal) }));

      fireEvent.change(query, { target: { value: '机柜2' } });
      fireEvent.change(query, { target: { value: '' } });
      expect(query).toHaveProperty('value', '');
      expect(screen.getByText('请先选择上游')).not.toBeNull();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      expect(getSourceDataByApiId).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it('debounces a number upstream one trailing request', async () => {
    vi.useFakeTimers();
    getSourceDataByApiId.mockResolvedValue({
      data: [{ id: 'rack-1', name: '机柜1' }],
      warnings: [],
    });
    const source = {
      id: 12,
      name: 'by-limit',
      params: [
        {
          name: 'limit',
          alias_name: '数量',
          type: 'number',
          filterType: 'params',
          value: null,
        },
        {
          name: 'rack_id',
          alias_name: '机柜',
          type: 'string',
          filterType: 'params',
          value: null,
          inputConfig: {
            control: 'select',
            optionsSource: {
              type: 'dynamic',
              sourceId: 16,
              valueField: 'id',
              labelField: 'name',
              queryParams: { limit: { ref: 'limit' } },
            },
          },
        },
      ],
    } as DatasourceItem;

    try {
      render(
        <QueryForm
          source={source}
          initialParams={{ limit: null, rack_id: null }}
          globalFilters={[]}
        />,
      );
      const limit = screen.getByRole('spinbutton');
      fireEvent.change(limit, { target: { value: '4' } });
      fireEvent.change(limit, { target: { value: '12' } });
      expect(getSourceDataByApiId).not.toHaveBeenCalled();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(300);
      });
      expect(getSourceDataByApiId).toHaveBeenCalledTimes(1);
      expect(getSourceDataByApiId).toHaveBeenCalledWith(16, { limit: 12 }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    } finally {
      vi.useRealTimers();
    }
  });

  it('reloads immediately when an upstream radio is selected', async () => {
    vi.useFakeTimers();
    getSourceDataByApiId.mockResolvedValue({
      data: [{ id: 'rack-1', name: '机柜1' }],
      warnings: [],
    });
    const source = {
      id: 13,
      name: 'by-area',
      params: [
        {
          name: 'area_id',
          alias_name: '分区',
          type: 'string',
          filterType: 'params',
          value: null,
          inputConfig: {
            control: 'radio',
            optionsSource: {
              type: 'static',
              staticItems: [
                { label: '一区', value: 'a1' },
                { label: '二区', value: 'a2' },
              ],
            },
          },
        },
        {
          name: 'rack_id',
          alias_name: '机柜',
          type: 'string',
          filterType: 'params',
          value: null,
          inputConfig: {
            control: 'select',
            optionsSource: {
              type: 'dynamic',
              sourceId: 17,
              valueField: 'id',
              labelField: 'name',
              queryParams: { area_id: { ref: 'area_id' } },
            },
          },
        },
      ],
    } as DatasourceItem;

    try {
      render(
        <QueryForm
          source={source}
          initialParams={{ area_id: null, rack_id: null }}
          globalFilters={[]}
        />,
      );
      expect(getSourceDataByApiId).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('radio', { name: '二区' }));
      await act(async () => {
        await Promise.resolve();
      });
      expect(getSourceDataByApiId).toHaveBeenCalledTimes(1);
      expect(getSourceDataByApiId).toHaveBeenCalledWith(17, { area_id: 'a2' }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    } finally {
      vi.useRealTimers();
    }
  });

  it('sends the data variable value column into a dependent options query', async () => {
    getSourceDataByApiId.mockImplementation(async (id: number) => {
      if (id === 3) {
        return {
          data: [{ monitor_object_id: '17' }, { monitor_object_id: '18' }],
          warnings: [],
        };
      }
      return { data: [{ id: 'inst-1', name: '实例1' }], warnings: [] };
    });
    const source = {
      id: 7,
      name: 'alerts',
      params: [
        {
          name: 'monitor_object_id',
          alias_name: '监控对象',
          type: 'string',
          filterType: 'params',
          value: null,
        },
        {
          name: 'instance_ids',
          alias_name: '实例',
          type: 'string',
          filterType: 'params',
          value: null,
          inputConfig: {
            control: 'select',
            multiple: true,
            optionsSource: {
              type: 'dynamic',
              sourceId: 9,
              valueField: 'id',
              labelField: 'name',
              queryParams: {
                page: 1,
                page_size: 100,
                monitor_object_id: { ref: 'monitor_object_id' },
              },
            },
          },
        },
      ],
    } as DatasourceItem;

    render(
      <DataVariableRuntimeProvider
        variables={[{
          id: 'dv_map',
          name: '映射',
          dataSourceId: 3,
          valueField: 'monitor_object_id',
          params: {},
        }]}
        referencedValues={{ monitor_object_id: { dataVariableId: 'dv_map' } }}
        filterValues={{}}
      >
        <QueryForm
          source={source}
          initialParams={{
            monitor_object_id: { dataVariableId: 'dv_map' },
            instance_ids: null,
          }}
          globalFilters={[]}
        />
      </DataVariableRuntimeProvider>,
    );

    await waitFor(() => {
      expect(getSourceDataByApiId).toHaveBeenCalledWith(9, {
        page: 1,
        page_size: 100,
        monitor_object_id: ['17', '18'],
      }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    });
    expect(getSourceDataByApiId).not.toHaveBeenCalledWith(
      9,
      expect.objectContaining({
        monitor_object_id: { dataVariableId: 'dv_map' },
      }),
      undefined,
    );
  });

  it('opens input config from a 配置选项 link on the label', () => {
    const onEdit = vi.fn();
    render(
      <Form>
        <DataSourceParamsConfig
          selectedDataSource={{
            ...dataSource,
            params: [{ ...regionParam, desc: '按主机当前状态筛选' }],
          }}
          includeFilterTypes={['params', 'fixed']}
          onEditInputConfig={onEdit}
        />
      </Form>,
    );

    const regionLabel = screen.getByText('地域').closest('.ant-form-item-label') as HTMLElement;
    const button = within(regionLabel).getByRole('button', { name: '配置选项' });
    expect(button.querySelector('.anticon')).toBeNull();
    const labelText = screen.getByText('地域');
    const helpIcon = regionLabel.querySelector('.anticon-question-circle');
    expect(helpIcon).not.toBeNull();
    expect(labelText.compareDocumentPosition(helpIcon as Node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect((helpIcon as Node).compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(button);
    expect(onEdit).toHaveBeenCalledTimes(1);
    expect(onEdit.mock.calls[0]?.[0]).toMatchObject({ name: 'cloud_region_ids' });
    expect(screen.queryByText(/·/)).toBeNull();
  });
});

const FilterForm = ({
  definition,
  value,
  initialBinding,
  param = followedSource.params[0],
}: {
  definition?: UnifiedFilterDefinition;
  value?: UnifiedFilterDefinition['defaultValue'];
  initialBinding?: boolean;
  param?: ParamItem;
}) => {
  const [bindings, setBindings] = React.useState<Record<string, boolean>>(
    definition && initialBinding != null ? { [definition.id]: initialBinding } : {},
  );
  return (
    <Form initialValues={{ params: { [param.name]: param.value } }}>
      <DataSourceParamsConfig
        selectedDataSource={{ ...followedSource, params: [{ ...param, required: true }] }}
        globalFilters={definition ? [definition] : []}
        globalFilterValues={definition ? { [definition.id]: value ?? null } : {}}
        filterBindings={bindings}
        onFilterBindingsChange={setBindings}
      />
      <Form.Item shouldUpdate noStyle>
        {(form) => <output>{JSON.stringify(form.getFieldValue('params'))}</output>}
      </Form.Item>
      <button type="submit">确认</button>
    </Form>
  );
};

describe('DataSourceParamsConfig 组件筛选参数', () => {
  it('目录选项依赖缺失时阻止确认，另一侧提供联动筛选后使用其值并允许确认', async () => {
    getSourceDataByApiId.mockResolvedValue({ data: [{ id: 'dev-1', name: '设备1' }] });
    const onFinish = vi.fn();
    const source = {
      ...followedSource,
      params: [{ ...followedSource.params[1], filterType: 'filter' as const }],
    };
    const form = (siblingFilters: ParamItem[]) => (
      <Form onFinish={onFinish}>
        <DataSourceParamsConfig
          selectedDataSource={source}
          globalFilters={[]}
          siblingFilters={siblingFilters}
          onFilterBindingsChange={vi.fn()}
        />
        <button type="submit">确认</button>
      </Form>
    );
    const view = render(form([]));
    fireEvent.click(screen.getByText('确认'));
    expect(await screen.findByText('dashboard.filterDependencyMissing')).toBeTruthy();
    expect(onFinish).not.toHaveBeenCalled();
    view.rerender(form([followedSource.params[0]]));
    await waitFor(() => expect(getSourceDataByApiId).toHaveBeenCalledWith(
      12, { room_id: 'local-room' }, expect.anything(),
    ));
    fireEvent.click(screen.getByText('确认'));
    await waitFor(() => expect(onFinish).toHaveBeenCalledTimes(1));
  });

  it('跟随全局多选与时间范围时，校验显示值并保留原来的组件独立值', async () => {
    const onFinish = vi.fn();
    const params: ParamItem[] = [
      { ...followedSource.params[0], required: true, value: [], inputConfig: {
        control: 'select', multiple: true,
        optionsSource: { type: 'static', staticItems: [{ label: '机房 A', value: 'room-a' }] },
      } },
      { name: 'time', alias_name: '时间范围', type: 'timeRange', filterType: 'filter', required: true, value: null },
    ];
    const local = { site_id: [], time: null };
    render(
      <Form initialValues={{ params: local }} onFinish={onFinish}>
        <DataSourceParamsConfig
          selectedDataSource={{ ...followedSource, params }}
          globalFilters={[
            { ...siteFilter, inputConfig: params[0].inputConfig },
            { ...siteFilter, id: 'time__timeRange', key: 'time', type: 'timeRange', name: '时间范围' },
          ]}
          globalFilterValues={{ [siteFilter.id]: ['room-a'], time__timeRange: { selectValue: 10080 } }}
          onFilterBindingsChange={vi.fn()}
        />
        <button type="submit">确认</button>
      </Form>,
    );
    fireEvent.click(screen.getByText('确认'));
    await waitFor(() => expect(onFinish).toHaveBeenCalledWith({ params: local }));
  });

  it('先展示普通和固定参数，再展示筛选参数，分区内保留数据源顺序', () => {
    const params: ParamItem[] = [
      followedSource.params[0],
      regionParam,
      { name: 'host', type: 'string', filterType: 'filter', alias_name: '主机', value: '' },
      { name: 'step', type: 'string', filterType: 'fixed', alias_name: '步长', value: '5m' },
    ];
    const { rerender } = render(
      <Form>
        <DataSourceParamsConfig selectedDataSource={{ ...followedSource, params }} onFilterBindingsChange={vi.fn()} />
      </Form>,
    );
    expect(screen.getAllByRole('heading').map((item) => item.textContent)).toEqual([
      'dashboard.queryParams', 'dashboard.filterParams',
    ]);
    expect(screen.getAllByRole<HTMLInputElement>('textbox').map((input) => input.id)).toEqual([
      'params_cloud_region_ids', 'params_step', 'params_site_id', 'params_host',
    ]);
    rerender(
      <Form>
        <DataSourceParamsConfig selectedDataSource={{ ...followedSource, params }} includeFilterTypes={['params', 'fixed']} />
      </Form>,
    );
    expect(screen.getByRole('heading').textContent).toBe('dashboard.queryParams');
  });

  it('新建时可先填值，切换联动不丢失输入，必填项标星', () => {
    render(<FilterForm />);
    const heading = screen.getByRole('heading');
    expect(heading.textContent).toBe('dashboard.filterParams');
    const toggle = screen.getByRole('switch');
    expect(toggle.getAttribute('aria-checked')).toBe('true');
    expect(screen.getByText('机房').closest('label')?.classList.contains('ant-form-item-required')).toBe(true);
    const input = screen.getByRole<HTMLInputElement>('textbox');
    expect(input.disabled).toBe(false);
    fireEvent.change(input, { target: { value: 'new-room' } });
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    expect(screen.getByRole('heading')).toBe(heading);
    expect(screen.getByRole('textbox')).toBe(input);
    fireEvent.click(toggle);
    expect(input.value).toBe('new-room');
    expect(screen.getByRole('status').textContent).toContain('new-room');
  });

  it('跟随已应用值，首次关闭继承全局值，再次关闭恢复独立值', () => {
    const view = render(<FilterForm definition={siteFilter} value="global-room" />);
    const toggle = screen.getByRole('switch');
    const input = screen.getByRole<HTMLInputElement>('textbox');
    expect(input.disabled).toBe(true);
    expect(input.value).toBe('global-room');
    fireEvent.click(toggle);
    expect(input.disabled).toBe(false);
    expect(input.value).toBe('global-room');
    fireEvent.change(input, { target: { value: 'my-room' } });
    view.rerender(<FilterForm definition={siteFilter} value="updated-room" />);
    expect(input.value).toBe('my-room');
    fireEvent.click(toggle);
    expect(input.value).toBe('updated-room');
    expect(input.disabled).toBe(true);
    fireEvent.click(toggle);
    expect(input.value).toBe('my-room');
  });

  it('全局值清空时不回退到本地值，必填提示指向全局筛选', async () => {
    render(<FilterForm definition={siteFilter} value={null} />);
    expect(screen.getByRole<HTMLInputElement>('textbox').value).toBe('');
    fireEvent.click(screen.getByText('确认'));
    expect(await screen.findByText('dashboard.filterLinkedRequired')).toBeTruthy();
    fireEvent.click(screen.getByRole('switch'));
    await waitFor(() => expect(screen.queryByText('dashboard.filterLinkedRequired')).toBeNull());
  });

  it('保留已保存的独立值，包括用户主动清空的值', () => {
    render(<FilterForm definition={siteFilter} value="global-room" initialBinding={false} />);
    const toggle = screen.getByRole('switch');
    const input = screen.getByRole<HTMLInputElement>('textbox');
    expect(input.value).toBe('local-room');
    fireEvent.change(input, { target: { value: '' } });
    fireEvent.click(toggle);
    expect(input.value).toBe('global-room');
    fireEvent.click(toggle);
    expect(input.value).toBe('');
  });

  it.each([
    [{ selectValue: 60 }, 60],
    [{ start: '2026-01-01T00:00:00Z', end: '2026-01-02T00:00:00Z' }, [1767225600000, 1767312000000]],
  ] as const)('关闭联动时转换全局时间格式 %j', (value, expected) => {
    render(
      <FilterForm
        definition={{ ...siteFilter, id: 'time__timeRange', key: 'time', type: 'timeRange' }}
        value={value}
        param={{ name: 'time', alias_name: '时间', type: 'timeRange', filterType: 'filter', value: 1440 }}
      />,
    );
    fireEvent.click(screen.getByRole('switch'));
    expect(screen.getByRole('status').textContent).toBe(JSON.stringify({ time: expected }));
  });

  it('关闭联动时保留多选值及数值零', () => {
    const inputConfig = {
      control: 'select' as const,
      multiple: true,
      optionsSource: { type: 'static' as const, staticItems: [{ label: 'A', value: 0 }, { label: 'B', value: 2 }] },
    };
    render(
      <FilterForm
        definition={{ ...siteFilter, inputConfig }}
        value={[0, 2]}
        param={{ ...followedSource.params[0], value: [], inputConfig }}
      />,
    );
    fireEvent.click(screen.getByRole('switch'));
    expect(screen.getByRole('status').textContent).toBe(JSON.stringify({ site_id: [0, 2] }));
  });

  it('全局停用时保留可编辑的独立值，禁止直接启用页面筛选', () => {
    render(<FilterForm definition={{ ...siteFilter, enabled: false }} value="ignored" />);
    const toggle = screen.getByRole<HTMLButtonElement>('switch');
    expect(toggle.disabled).toBe(true);
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    const input = screen.getByRole<HTMLInputElement>('textbox');
    expect(input.disabled).toBe(false);
    expect(input.value).toBe('local-room');
  });
});
