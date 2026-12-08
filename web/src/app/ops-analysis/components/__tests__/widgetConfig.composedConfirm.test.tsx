import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import type { LayoutItem } from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import ViewConfig from '@/app/ops-analysis/components/widgetConfig';

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
});

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/hooks/useUnsavedConfirm', () => ({
  default: () => (_dirty: boolean | (() => boolean), onClose?: () => void) => {
    onClose?.();
  },
}));

vi.mock('@/app/ops-analysis/api/dataSource', () => ({
  useDataSourceApi: () => ({
    getSourceDataByApiId: vi.fn(async () => ({ data: [] })),
    getDataSourceDetail: vi.fn(),
  }),
}));

vi.mock('@/app/ops-analysis/components/widgetSelector', () => ({
  default: () => null,
}));

vi.mock('@/app/ops-analysis/components/paramInputConfigEditor', () => ({
  ParamInputConfigEditor: () => null,
}));

vi.mock('@/app/ops-analysis/components/paramsConfig', () => ({
  default: () => null,
}));

vi.mock(
  '@/app/ops-analysis/components/widgetConfig/hooks/useNetworkStatusTopologyConfig',
  () => ({
    useNetworkStatusTopologyConfig: () => ({
      instanceOptions: [],
      instanceOptionsLoading: false,
      resetInstanceOptions: vi.fn(),
      loadInstanceOptions: vi.fn(),
    }),
  }),
);

vi.mock('@/app/ops-analysis/hooks/useSingleValueConfig', () => ({
  useSingleValueConfig: () => ({
    thresholdColors: [],
    setThresholdColors: vi.fn(),
    selectedFields: ['value'],
    setSelectedFields: vi.fn(),
    resetSingleValueConfig: vi.fn(),
    singleValueTreeData: [],
    loadingSingleValueData: false,
    compareAvailable: false,
    handleSingleValueFieldChange: vi.fn(),
    handleThresholdChange: vi.fn(),
    handleThresholdBlur: vi.fn(),
    addThreshold: vi.fn(),
    removeThreshold: vi.fn(),
  }),
}));

vi.mock('@/app/cmdb/(pages)/assetManage/management/list/selectIcon', () => ({
  default: () => null,
}));

vi.mock('@/app/ops-analysis/components/widgetConfig/hooks/useTableConfig', () => ({
  useTableConfig: () => ({
    displayColumns: [],
    filterFields: [],
    detectedDisplayColumns: [],
    displayColumnsError: '',
    setDisplayColumns: vi.fn(),
    setFilterFields: vi.fn(),
    setDetectedDisplayColumns: vi.fn(),
    setDisplayColumnsError: vi.fn(),
    setParamsChangedAfterProbe: vi.fn(),
    resetTableConfig: vi.fn(),
    handleChartTypeChange: vi.fn(),
    probeDefaultDisplayColumns: vi.fn(async () => []),
    handleAddFilterField: vi.fn(),
    handleDeleteFilterField: vi.fn(),
    handleFilterFieldChange: vi.fn(),
    handleAddDisplayColumn: vi.fn(),
    handleDeleteDisplayColumn: vi.fn(),
    handleDisplayColumnChange: vi.fn(),
    handleDisplayColumnStyleChange: vi.fn(),
    handleDisplayColumnKeyBlur: vi.fn(),
    handleDisplayColumnDragEnd: vi.fn(),
    handleReProbeColumns: vi.fn(),
    createDefaultFilterField: vi.fn(),
    createDefaultDisplayColumn: vi.fn(),
  }),
}));

vi.mock('@/app/ops-analysis/components/widgetDataRenderer', () => ({
  default: () => <div data-testid="mock-preview-renderer" />,
}));

afterEach(cleanup);

const dataSource = {
  id: 7,
  name: 'Line Mock',
  chart_type: ['line', 'bar'],
  field_schema: [
    { key: 'day', title: '日期', value_type: 'string' },
    { key: 'cpu', title: 'CPU', value_type: 'number' },
  ],
  params: [],
} as DatasourceItem;

const geometry = { x: 0, y: 0, w: 8, h: 6, groupId: null };

const source = (patch: Record<string, unknown>) => ({
  chartType: 'bar',
  dataSource: 7,
  dimensionField: 'day',
  valueFields: ['cpu'],
  mergeTitle: '延迟',
  ...geometry,
  ...patch,
});

const composedItem = (partner: Record<string, unknown>): LayoutItem => ({
  i: 'composed-1',
  x: 0,
  y: 0,
  w: 8,
  h: 6,
  name: '合成',
  description: '',
  valueConfig: {
    chartType: 'composedLineBar',
    sources: [
      source({ mergeTitle: '延迟', chartType: 'bar' }),
      source({ mergeTitle: '流量', chartType: 'line', x: 8, ...partner }),
    ],
  },
});

const manager = {
  selectedDataSource: dataSource,
  setSelectedDataSource: vi.fn(),
  ensureDataSource: async () => dataSource,
  setDefaultParamValues: vi.fn(),
  restoreUserParamValues: vi.fn(),
  processFormParamsForSubmit: () => [],
  dataSources: [dataSource],
  dataSourcesLoading: false,
  fetchDataSources: vi.fn(),
  loadCanvasDataSources: vi.fn(),
  findDataSource: () => dataSource,
};

const renderComposed = (partner: Record<string, unknown>, onConfirm = vi.fn()) => {
  render(
    <ViewConfig
      open
      item={composedItem(partner)}
      onConfirm={onConfirm}
      onClose={() => undefined}
      dataSourceManager={manager as never}
    />,
  );
  return onConfirm;
};

const selectedSegmentText = () => [...document.querySelectorAll('.ant-segmented-item-selected')]
  .map((node) => node.textContent || '')
  .join(' ');

const visibleError = (text: string) => {
  const node = screen.getByText(text);
  expect(node.closest('.hidden')).toBeNull();
  return node;
};

describe('composed config confirm', () => {
  it('rejects a hidden source with no data source and switches to it', async () => {
    const user = userEvent.setup();
    const onConfirm = renderComposed({ dataSource: undefined });
    expect(await screen.findByText('延迟')).toBeTruthy();
    await user.click(screen.getByTestId('widget-config-apply'));
    await waitFor(() => {
      expect(selectedSegmentText()).toContain('流量');
      visibleError('common.selectTip');
    });
    expect(selectedSegmentText()).not.toContain('延迟');
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.getByTestId('widget-config-apply')).toBeTruthy();
  });

  it('rejects a hidden source with a blocked interaction url and shows that field', async () => {
    const user = userEvent.setup();
    const onConfirm = renderComposed({
      interaction: {
        kind: 'data',
        name: '打开',
        url: 'javascript:alert(1)',
        openMode: 'sameTab',
      },
    });
    expect(await screen.findByText('延迟')).toBeTruthy();
    await user.click(screen.getByTestId('widget-config-apply'));
    await waitFor(() => {
      expect(selectedSegmentText()).toContain('流量');
      visibleError('dashboard.interactionUrlBlocked');
    });
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it('shows the switched source interaction error when the other source failed on data', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <ViewConfig
        open
        item={{
          i: 'composed-both',
          x: 0,
          y: 0,
          w: 8,
          h: 6,
          name: '合成',
          description: '',
          valueConfig: {
            chartType: 'composedLineBar',
            sources: [
              source({ mergeTitle: '延迟', chartType: 'bar', dataSource: undefined }),
              source({
                mergeTitle: '流量',
                chartType: 'line',
                x: 8,
                interaction: {
                  kind: 'data',
                  name: '打开',
                  url: 'javascript:alert(1)',
                  openMode: 'sameTab',
                },
              }),
            ],
          },
        }}
        onConfirm={onConfirm}
        onClose={() => undefined}
        dataSourceManager={manager as never}
      />,
    );
    expect(await screen.findByText('延迟')).toBeTruthy();
    await user.click(screen.getByTestId('widget-config-apply'));
    await waitFor(() => {
      expect(selectedSegmentText()).toContain('流量');
      expect(document.querySelector('.ant-tabs-tab-active')?.textContent).toContain('dashboard.interactionTab');
      visibleError('dashboard.interactionUrlBlocked');
    });
    expect(selectedSegmentText()).not.toContain('延迟');
    expect(screen.getByText('common.selectTip').closest('.hidden')).not.toBeNull();
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.getByTestId('widget-config-apply')).toBeTruthy();
  });

  it('saves when both sources are valid', async () => {
    const user = userEvent.setup();
    const onConfirm = renderComposed({});
    expect(await screen.findByText('延迟')).toBeTruthy();
    await user.click(screen.getByTestId('widget-config-apply'));
    await waitFor(() => {
      expect(onConfirm).toHaveBeenCalledTimes(1);
    });
    const saved = onConfirm.mock.calls[0][0] as { chartType?: string; seriesVisibility?: unknown; sources?: Array<{ dataSource?: number; mergeTitle?: string }> };
    expect(saved.chartType).toBe('composedLineBar');
    expect(saved).not.toHaveProperty('seriesVisibility');
    expect(saved.sources?.map((item) => item.dataSource)).toEqual([7, 7]);
    expect(saved.sources?.map((item) => item.mergeTitle)).toEqual(['延迟', '流量']);
  });
});
