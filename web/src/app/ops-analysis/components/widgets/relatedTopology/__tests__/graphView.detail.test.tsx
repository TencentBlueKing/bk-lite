import React, { act } from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen } from '@testing-library/react';
import { IntlProvider } from 'react-intl';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { ThemeProvider } from '@/theme';
import type { RelatedTopologyGraphModel } from '../types';
import RelatedTopologyGraphView from '../graphView';

type CellAttrs = Record<string, Record<string, unknown>>;

const mergeAttrs = (current: CellAttrs, next: CellAttrs): CellAttrs => {
  const merged: CellAttrs = { ...current };
  Object.entries(next).forEach(([selector, attrs]) => {
    const nextSelector = { ...(merged[selector] || {}) };
    Object.entries(attrs).forEach(([key, value]) => {
      if (value !== undefined) {
        nextSelector[key] = value;
      }
    });
    merged[selector] = nextSelector;
  });
  return merged;
};

const graphState = vi.hoisted(() => ({
  handlers: new Map<string, Array<(payload?: unknown) => void>>(),
  cells: new Map<string, {
    attrs: Record<string, Record<string, unknown>>;
    setAttrs: (attrs: Record<string, Record<string, unknown>>) => void;
  }>(),
}));

const widgetState = vi.hoisted(() => ({
  declared: {
    'cmdb.baseInfo': true,
    'monitor.monitorView': true,
    'monitor.alertList': true,
  } as Record<string, boolean>,
}));

vi.mock('@antv/x6', () => {
  class FakeGraph {
    static registerNode() {}

    constructor() {}

    on(event: string, handler: (payload?: unknown) => void) {
      const list = graphState.handlers.get(event) || [];
      list.push(handler);
      graphState.handlers.set(event, list);
    }

    addNodes(nodes: Array<{ id: string; attrs?: CellAttrs }>) {
      nodes.forEach((node) => {
        const cell = {
          attrs: { ...(node.attrs || {}) },
          setAttrs(attrs: CellAttrs) {
            cell.attrs = mergeAttrs(cell.attrs, attrs);
          },
        };
        graphState.cells.set(node.id, cell);
      });
    }

    addEdges() {}

    getCellById(id: string) {
      return graphState.cells.get(id);
    }

    findViewByCell() {
      return {
        container: {
          getBoundingClientRect: () => ({
            left: 0,
            top: 0,
            width: 180,
            height: 64,
          }),
        },
      };
    }

    zoom() { return 1; }
    zoomTo() {}
    zoomToFit() {}
    resize() {}
    dispose() {
      graphState.handlers.clear();
      graphState.cells.clear();
    }
  }

  return { Graph: FakeGraph };
});

vi.mock('@/components/model-icons/catalog', () => ({
  getIconUrl: () => '',
}));

vi.mock('@/context/appCapabilities', () => ({
  useAppWidget: (key: string) => ({
    status: 'ready',
    declared: Boolean(widgetState.declared[key]),
    loadWidget: async () => ({
      default: ({ instUuid, monitorId }: { instUuid?: string; monitorId?: string }) => (
        <div data-testid={`widget-${key}`}>{instUuid || monitorId}</div>
      ),
    }),
  }),
  useLazyAppWidget: ({
    loadWidget,
    active,
  }: {
    loadWidget: null | (() => Promise<{ default: React.ComponentType<Record<string, string>> }>);
    active: boolean;
  }) => {
    const [Widget, setWidget] = React.useState<React.ComponentType<Record<string, string>> | null>(null);
    React.useEffect(() => {
      if (!active || !loadWidget) return;
      void loadWidget().then((mod) => setWidget(() => mod.default));
    }, [active, loadWidget]);
    return { Widget: active ? Widget : null, loadFailed: false };
  },
}));

const messages = {
  'dashboard.applicationTopologyCmdbTab': 'CMDB 信息',
  'dashboard.applicationTopologyMonitorTab': '监控信息',
  'dashboard.applicationTopologyAlertTab': '告警信息',
  'dashboard.applicationTopologyUnmonitored': '未接入',
  'dashboard.applicationTopologyNormal': '正常',
  'dashboard.applicationTopologyWarning': '警告',
  'dashboard.applicationTopologyError': '错误',
  'dashboard.applicationTopologyCritical': '严重',
  'dashboard.applicationTopologyCloseDetail': '关闭详情',
  'dashboard.applicationTopologyShareDetail': '分享态展示拓扑与告警染色，完整 CMDB 与监控详情请在控制台打开',
  'dashboard.applicationTopologyWidgetUnavailable': '当前环境未提供该信息',
};

const unmonitoredCenterModel: RelatedTopologyGraphModel = {
  centerId: 'order-service',
  empty: false,
  nodes: [
    {
      id: 'order-service',
      name: '订单服务',
      modelId: 'application',
      modelName: '应用',
      isCenter: true,
      monitorId: '',
      alertCount: null,
      maxLevel: null,
      x: 0,
      y: 0,
    },
    {
      id: 'host-01',
      name: 'host-01',
      modelId: 'host',
      modelName: '主机',
      isCenter: false,
      monitorId: 'mon-1',
      alertCount: 0,
      maxLevel: null,
      x: 360,
      y: 0,
    },
  ],
  edges: [],
};

const model: RelatedTopologyGraphModel = {
  centerId: 'center-1',
  empty: false,
  nodes: [
    {
      id: 'center-1',
      name: 'host-01',
      modelId: 'host',
      modelName: '主机',
      isCenter: true,
      monitorId: 'mon-1',
      alertCount: 3,
      maxLevel: 'critical',
      x: 0,
      y: 0,
    },
    {
      id: 'neighbor-1',
      name: 'sw-01',
      modelId: 'switch',
      modelName: '交换机',
      isCenter: false,
      monitorId: '',
      alertCount: null,
      maxLevel: null,
      x: 360,
      y: 0,
    },
  ],
  edges: [],
};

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
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
    configurable: true,
    get() { return 800; },
  });
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
    configurable: true,
    get() { return 400; },
  });
  if (!globalThis.ResizeObserver) {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

afterEach(() => {
  cleanup();
  graphState.handlers.clear();
  graphState.cells.clear();
  widgetState.declared = {
    'cmdb.baseInfo': true,
    'monitor.monitorView': true,
    'monitor.alertList': true,
  };
});

const renderGraph = (
  shareMode = false,
  graphModel: RelatedTopologyGraphModel = model,
) => render(
  <IntlProvider locale="zh" messages={messages}>
    <ThemeProvider>
      <RelatedTopologyGraphView model={graphModel} shareMode={shareMode} />
    </ThemeProvider>
  </IntlProvider>,
);

const clickNode = (id: string) => {
  act(() => {
    (graphState.handlers.get('node:click') || []).forEach((handler) => {
      handler({ node: { id } });
    });
  });
};

const clickBlank = () => {
  act(() => {
    (graphState.handlers.get('blank:click') || []).forEach((handler) => {
      handler();
    });
  });
};

describe('related topology node detail drawer', () => {
  it('opens the alerting node on the alerts tab with its summary', async () => {
    renderGraph();
    clickNode('center-1');

    expect(await screen.findByText('host-01')).toBeTruthy();
    expect(screen.getByText(/主机 · 严重 · 3/)).toBeTruthy();
    expect(screen.getByRole('tab', { name: '告警信息' }).getAttribute('aria-selected')).toBe('true');
    expect((await screen.findByTestId('widget-monitor.alertList')).textContent).toBe('mon-1');
  });

  it('switches the default tab when another node is selected', async () => {
    renderGraph();
    clickNode('center-1');
    expect(await screen.findByRole('tab', { name: '告警信息' })).toBeTruthy();

    clickNode('neighbor-1');
    expect(await screen.findByText('sw-01')).toBeTruthy();
    expect(screen.getByText(/交换机 · 未接入/)).toBeTruthy();
    expect(screen.queryByText(/交换机 · 正常 · 0/)).toBeNull();
    expect(screen.getByRole('tab', { name: 'CMDB 信息' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByRole('tab', { name: '告警信息' })).toBeNull();
    expect((await screen.findByTestId('widget-cmdb.baseInfo')).textContent).toBe('neighbor-1');

    clickNode('center-1');
    expect(await screen.findByText('host-01')).toBeTruthy();
    expect(screen.getByRole('tab', { name: '告警信息' }).getAttribute('aria-selected')).toBe('true');
  });

  it('hides dynamic tabs in share mode and keeps the summary', async () => {
    renderGraph(true);
    clickNode('center-1');

    expect(await screen.findByText('host-01')).toBeTruthy();
    expect(screen.getByText(/主机 · 严重 · 3/)).toBeTruthy();
    expect(screen.queryByRole('tab')).toBeNull();
    expect(screen.getByText('分享态展示拓扑与告警染色，完整 CMDB 与监控详情请在控制台打开')).toBeTruthy();
  });

  it('clears the drawer when the blank canvas is clicked', async () => {
    renderGraph();
    clickNode('center-1');
    expect(await screen.findByText('host-01')).toBeTruthy();

    clickBlank();
    expect(screen.queryByText(/主机 · 严重 · 3/)).toBeNull();
  });

  it('clears the dashed stroke on an unmonitored center after the drawer closes', async () => {
    renderGraph(false, unmonitoredCenterModel);
    const center = () => graphState.cells.get('order-service');

    expect(center()?.attrs.body?.strokeDasharray).toBe('none');

    clickNode('host-01');
    expect(await screen.findByText('host-01')).toBeTruthy();
    expect(center()?.attrs.body?.strokeDasharray).toBe('4 3');

    clickBlank();
    expect(screen.queryByText(/主机 · 正常 · 0/)).toBeNull();
    expect(center()?.attrs.body?.strokeDasharray).toBe('none');
  });

  it('keeps the alert badge stroke aligned with the card fill while selection changes', async () => {
    renderGraph();
    const center = () => graphState.cells.get('center-1');
    expect(center()?.attrs.badge?.stroke).toBe(center()?.attrs.body?.fill);

    clickNode('neighbor-1');
    expect(await screen.findByText('sw-01')).toBeTruthy();
    expect(center()?.attrs.badge?.stroke).toBe(center()?.attrs.body?.fill);

    clickBlank();
    expect(center()?.attrs.badge?.stroke).toBe(center()?.attrs.body?.fill);
  });
});
