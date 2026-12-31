import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  alertBadgeFill,
  alertCardStroke,
  ALERT_CARD_STROKE_WIDTH,
  buildRelatedTopologyGraph,
  formatAlertBadgeText,
  isEmptyRelatedTopology,
  relatedNodeCardAppearance,
  resolveAssociationLabel,
  resolveRelatedNodeMonitorState,
} from '../graphModel';
import {
  RELATED_TOPOLOGY_SCREEN_DARK_CHROME,
  RELATED_TOPOLOGY_VISUAL,
} from '../visual';
import { cssVariableMap, legacyVariableMap } from '@/theme/css-adapter';
import type { RelatedTopologyResponse } from '../types';

function isRegisteredThemeVar(value: string) {
  const name = value.match(/^var\((--[a-z0-9-]+)\)$/i)?.[1];
  if (!name) {
    return false;
  }
  return (
    Object.prototype.hasOwnProperty.call(legacyVariableMap, name)
    || Object.values(cssVariableMap).includes(name as `--${string}`)
  );
}

const CENTER = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
const NEIGHBOR = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';
const INTERFACE = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc';
const PEER = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd';

const payload = (
  overrides: Partial<RelatedTopologyResponse> = {},
): RelatedTopologyResponse => ({
  center_inst_uuid: CENTER,
  src_result: {
    inst_uuid: CENTER,
    inst_name: 'core-host',
    model_id: 'host',
    model_name: '主机',
    monitor_id: 'mon-center',
    alert_count: 3,
    max_level: 'error',
    children: [
      {
        inst_uuid: NEIGHBOR,
        inst_name: 'edge-switch',
        model_id: 'switch',
        model_name: '交换机',
        asst_id: 'connect',
        asst_name: '连接',
        monitor_id: '',
        alert_count: null,
        max_level: null,
        children: [],
      },
    ],
  },
  dst_result: {
    inst_uuid: CENTER,
    inst_name: 'core-host',
    model_id: 'host',
    model_name: '主机',
    monitor_id: 'mon-center',
    alert_count: 3,
    max_level: 'error',
    children: [],
  },
  ...overrides,
});

describe('formatAlertBadgeText', () => {
  it('hides unmapped and quiet nodes, and caps at 99+', () => {
    expect(formatAlertBadgeText(null)).toBeNull();
    expect(formatAlertBadgeText(0)).toBeNull();
    expect(formatAlertBadgeText(12)).toBe('12');
    expect(formatAlertBadgeText(99)).toBe('99');
    expect(formatAlertBadgeText(100)).toBe('99+');
  });
});

describe('alertBadgeFill', () => {
  it('uses fail token for critical/error and warning otherwise', () => {
    expect(alertBadgeFill('critical')).toBe('var(--color-fail)');
    expect(alertBadgeFill('error')).toBe('var(--color-fail)');
    expect(alertBadgeFill('warning')).toBe('var(--color-warning)');
  });

  it('only uses CSS variables that the theme adapter actually emits', () => {
    expect(isRegisteredThemeVar(alertBadgeFill('error'))).toBe(true);
    expect(isRegisteredThemeVar(alertBadgeFill('warning'))).toBe(true);
  });
});

describe('alertCardStroke', () => {
  it('tints the card outline with the badge color and keeps a 1px stroke', () => {
    expect(alertCardStroke(null, 'error')).toBeNull();
    expect(alertCardStroke(0, 'warning')).toBeNull();
    expect(alertCardStroke(2, 'error')).toEqual({
      stroke: 'var(--color-fail)',
      strokeWidth: ALERT_CARD_STROKE_WIDTH,
    });
    expect(alertCardStroke(1, 'warning')).toEqual({
      stroke: 'var(--color-warning)',
      strokeWidth: ALERT_CARD_STROKE_WIDTH,
    });
    expect(ALERT_CARD_STROKE_WIDTH).toBe(1);
    expect(ALERT_CARD_STROKE_WIDTH).toBeLessThan(
      RELATED_TOPOLOGY_VISUAL.card.activeBody.strokeWidth,
    );
  });
});

describe('buildRelatedTopologyGraph', () => {
  it('keeps a single center, right downstream neighbor, and unmapped vs noisy badge state', () => {
    const graph = buildRelatedTopologyGraph(payload());
    expect(graph.empty).toBe(false);
    expect(graph.nodes.map((node) => node.id)).toEqual([CENTER, NEIGHBOR]);
    const center = graph.nodes.find((node) => node.id === CENTER)!;
    const neighbor = graph.nodes.find((node) => node.id === NEIGHBOR)!;
    expect(center.isCenter).toBe(true);
    expect(center.x).toBe(0);
    expect(center.y).toBe(0);
    expect(neighbor.x).toBeGreaterThan(0);
    expect(formatAlertBadgeText(center.alertCount)).toBe('3');
    expect(formatAlertBadgeText(neighbor.alertCount)).toBeNull();
    expect(neighbor.monitorId).toBe('');
    expect(center.modelName).toBe('主机');
    expect(neighbor.modelName).toBe('交换机');
    expect(graph.edges[0]).toMatchObject({
      source: CENTER,
      target: NEIGHBOR,
      label: '连接',
    });
  });

  it('uses CMDB dst arrow direction: child points back to parent', () => {
    const graph = buildRelatedTopologyGraph(
      payload({
        src_result: {
          inst_uuid: CENTER,
          inst_name: 'test_2',
          model_id: 'switch',
          model_name: '交换机',
          children: [],
        },
        dst_result: {
          inst_uuid: CENTER,
          inst_name: 'test_2',
          model_id: 'switch',
          model_name: '交换机',
          children: [
            {
              inst_uuid: INTERFACE,
              inst_name: 'test_2',
              model_id: 'interface',
              model_name: '网络设备接口',
              asst_id: 'belong',
              asst_name: '属于',
              children: [
                {
                  inst_uuid: PEER,
                  inst_name: '123',
                  model_id: 'interface',
                  model_name: '网络设备接口',
                  asst_id: 'connect',
                  asst_name: '关联',
                  children: [],
                },
              ],
            },
          ],
        },
      }),
    );
    expect(graph.edges).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          source: INTERFACE,
          target: CENTER,
          label: '属于',
        }),
        expect.objectContaining({
          source: PEER,
          target: INTERFACE,
          label: '关联',
        }),
      ]),
    );
    const iface = graph.nodes.find((node) => node.id === INTERFACE)!;
    const peer = graph.nodes.find((node) => node.id === PEER)!;
    expect(iface.x).toBe(-RELATED_TOPOLOGY_VISUAL.columnGap);
    expect(peer.x).toBe(-RELATED_TOPOLOGY_VISUAL.columnGap * 2);
  });

  it('lays upstream on the left and downstream on the right so arrows read left to right', () => {
    const SYSTEM = 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee';
    const APP = CENTER;
    const HOST = NEIGHBOR;
    const graph = buildRelatedTopologyGraph(
      payload({
        src_result: {
          inst_uuid: APP,
          inst_name: '订单网关',
          model_id: 'application',
          model_name: '应用',
          children: [
            {
              inst_uuid: HOST,
              inst_name: 'host-01',
              model_id: 'host',
              model_name: '主机',
              asst_id: 'run',
              asst_name: '运行于',
              children: [],
            },
          ],
        },
        dst_result: {
          inst_uuid: APP,
          inst_name: '订单网关',
          model_id: 'application',
          model_name: '应用',
          children: [
            {
              inst_uuid: SYSTEM,
              inst_name: '订单中心',
              model_id: 'system',
              model_name: '应用系统',
              asst_id: 'contains',
              asst_name: '包含',
              children: [],
            },
          ],
        },
      }),
    );
    const system = graph.nodes.find((node) => node.id === SYSTEM)!;
    const app = graph.nodes.find((node) => node.id === APP)!;
    const host = graph.nodes.find((node) => node.id === HOST)!;
    expect(app.x).toBe(0);
    expect(app.y).toBe(0);
    expect(system.x).toBeLessThan(0);
    expect(host.x).toBeGreaterThan(0);
    expect(graph.edges).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          source: SYSTEM,
          target: APP,
          label: '包含',
        }),
        expect.objectContaining({
          source: APP,
          target: HOST,
          label: '运行于',
        }),
      ]),
    );
  });

  it('increases hop distance on both sides without overlapping columns', () => {
    const SRC_HOP2 = 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee';
    const DST_HOP2 = 'ffffffff-ffff-4fff-8fff-ffffffffffff';
    const graph = buildRelatedTopologyGraph(
      payload({
        src_result: {
          inst_uuid: CENTER,
          inst_name: 'core-host',
          children: [
            {
              inst_uuid: NEIGHBOR,
              inst_name: 'edge-switch',
              children: [
                {
                  inst_uuid: SRC_HOP2,
                  inst_name: 'src-hop-2',
                  children: [],
                },
              ],
            },
          ],
        },
        dst_result: {
          inst_uuid: CENTER,
          inst_name: 'core-host',
          children: [
            {
              inst_uuid: INTERFACE,
              inst_name: 'iface',
              children: [
                {
                  inst_uuid: DST_HOP2,
                  inst_name: 'dst-hop-2',
                  children: [],
                },
              ],
            },
          ],
        },
      }),
    );
    const byId = Object.fromEntries(graph.nodes.map((node) => [node.id, node]));
    expect(byId[CENTER].x).toBe(0);
    expect(byId[NEIGHBOR].x).toBe(RELATED_TOPOLOGY_VISUAL.columnGap);
    expect(byId[SRC_HOP2].x).toBe(RELATED_TOPOLOGY_VISUAL.columnGap * 2);
    expect(byId[INTERFACE].x).toBe(-RELATED_TOPOLOGY_VISUAL.columnGap);
    expect(byId[DST_HOP2].x).toBe(-RELATED_TOPOLOGY_VISUAL.columnGap * 2);
    expect(graph.edges).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ source: CENTER, target: NEIGHBOR }),
        expect.objectContaining({ source: NEIGHBOR, target: SRC_HOP2 }),
        expect.objectContaining({ source: INTERFACE, target: CENTER }),
        expect.objectContaining({ source: DST_HOP2, target: INTERFACE }),
      ]),
    );
  });

  it('keeps a bidirectional neighbor on one side and both semantic edges', () => {
    const graph = buildRelatedTopologyGraph(
      payload({
        src_result: {
          inst_uuid: CENTER,
          inst_name: 'core-host',
          children: [
            {
              inst_uuid: NEIGHBOR,
              inst_name: 'edge-switch',
              asst_name: '连接',
              children: [],
            },
          ],
        },
        dst_result: {
          inst_uuid: CENTER,
          inst_name: 'core-host',
          children: [
            {
              inst_uuid: NEIGHBOR,
              inst_name: 'edge-switch',
              asst_name: '连接',
              children: [],
            },
          ],
        },
      }),
    );
    const neighbors = graph.nodes.filter((node) => node.id === NEIGHBOR);
    expect(neighbors).toHaveLength(1);
    expect(neighbors[0].x).toBe(RELATED_TOPOLOGY_VISUAL.columnGap);
    expect(graph.edges).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ source: CENTER, target: NEIGHBOR }),
        expect.objectContaining({ source: NEIGHBOR, target: CENTER }),
      ]),
    );
  });

  it('keeps a closer downstream hop on the right when the same node is farther upstream', () => {
    const MID = INTERFACE;
    const graph = buildRelatedTopologyGraph(
      payload({
        src_result: {
          inst_uuid: CENTER,
          inst_name: 'core-host',
          children: [
            {
              inst_uuid: NEIGHBOR,
              inst_name: 'edge-switch',
              children: [],
            },
          ],
        },
        dst_result: {
          inst_uuid: CENTER,
          inst_name: 'core-host',
          children: [
            {
              inst_uuid: MID,
              inst_name: 'iface',
              children: [
                {
                  inst_uuid: NEIGHBOR,
                  inst_name: 'edge-switch',
                  children: [],
                },
              ],
            },
          ],
        },
      }),
    );
    const neighbor = graph.nodes.find((node) => node.id === NEIGHBOR)!;
    expect(neighbor.x).toBe(RELATED_TOPOLOGY_VISUAL.columnGap);
  });

  it('moves a closer upstream hop to the left when the same node is farther downstream', () => {
    const MID = INTERFACE;
    const graph = buildRelatedTopologyGraph(
      payload({
        src_result: {
          inst_uuid: CENTER,
          inst_name: 'core-host',
          children: [
            {
              inst_uuid: MID,
              inst_name: 'iface',
              children: [
                {
                  inst_uuid: NEIGHBOR,
                  inst_name: 'edge-switch',
                  children: [],
                },
              ],
            },
          ],
        },
        dst_result: {
          inst_uuid: CENTER,
          inst_name: 'core-host',
          children: [
            {
              inst_uuid: NEIGHBOR,
              inst_name: 'edge-switch',
              children: [],
            },
          ],
        },
      }),
    );
    const neighbor = graph.nodes.find((node) => node.id === NEIGHBOR)!;
    expect(neighbor.x).toBe(-RELATED_TOPOLOGY_VISUAL.columnGap);
  });

  it('uses English association fallbacks when asst_name is absent and no translator is passed', () => {
    expect(resolveAssociationLabel('', 'belong')).toBe('Belongs to');
    expect(resolveAssociationLabel(null, 'contains')).toBe('Contains');
    expect(resolveAssociationLabel('连接', 'connect')).toBe('连接');
  });

  it('translates asst_id through t() and still returns a non-empty asst_name unchanged', () => {
    const t = (id: string, fallback?: string) => (
      id === 'dashboard.associationType.belong' ? '属于' : (fallback ?? id)
    );
    expect(resolveAssociationLabel('', 'belong', t)).toBe('属于');
    expect(resolveAssociationLabel('连接', 'connect', t)).toBe('连接');
  });

  it('marks empty associations when both sides have no children', () => {
    const emptyPayload = payload({
      src_result: {
        inst_uuid: CENTER,
        inst_name: 'core-host',
        children: [],
      },
      dst_result: {
        inst_uuid: CENTER,
        inst_name: 'core-host',
        children: [],
      },
    });
    expect(isEmptyRelatedTopology(emptyPayload)).toBe(true);
    expect(buildRelatedTopologyGraph(emptyPayload).empty).toBe(true);
    expect(buildRelatedTopologyGraph(emptyPayload).nodes).toHaveLength(1);
  });

  it('does not treat count 0 as unmapped', () => {
    const quiet = payload({
      src_result: {
        inst_uuid: CENTER,
        inst_name: 'core-host',
        monitor_id: 'mon-center',
        alert_count: 0,
        max_level: null,
        children: [],
      },
      dst_result: {},
    });
    const graph = buildRelatedTopologyGraph(quiet);
    expect(graph.nodes[0].monitorId).toBe('mon-center');
    expect(graph.nodes[0].alertCount).toBe(0);
    expect(formatAlertBadgeText(graph.nodes[0].alertCount)).toBeNull();
    expect(resolveRelatedNodeMonitorState(graph.nodes[0])).toBe('quiet');
  });

  it('keeps column and row gaps larger than the card so nodes cannot overlap', () => {
    expect(RELATED_TOPOLOGY_VISUAL.rowGap).toBeGreaterThan(
      RELATED_TOPOLOGY_VISUAL.nodeHeight,
    );
    expect(RELATED_TOPOLOGY_VISUAL.columnGap).toBeGreaterThan(
      RELATED_TOPOLOGY_VISUAL.nodeWidth,
    );
    const graph = buildRelatedTopologyGraph(payload());
    const neighbor = graph.nodes.find((node) => node.id === NEIGHBOR)!;
    expect(neighbor.x).toBe(RELATED_TOPOLOGY_VISUAL.columnGap);
  });

  it('reuses the system topology canvas, grid, and card chrome', () => {
    expect(RELATED_TOPOLOGY_VISUAL.canvas.background).toContain('radial-gradient');
    expect(RELATED_TOPOLOGY_VISUAL.grid.color).toContain('116, 145, 181');
    expect(RELATED_TOPOLOGY_VISUAL.card.defaultBody.filter).toContain('drop-shadow');
    expect(RELATED_TOPOLOGY_VISUAL.card.activeBody.stroke).toBe('#0070fa');
  });
});

describe('relatedNodeCardAppearance', () => {
  it('does not present an unmapped node as a quiet monitored node', () => {
    const unmapped = relatedNodeCardAppearance({
      isCenter: false,
      monitorId: '',
      alertCount: null,
      maxLevel: null,
    });
    const quiet = relatedNodeCardAppearance({
      isCenter: false,
      monitorId: 'mon-1',
      alertCount: 0,
      maxLevel: null,
    });

    expect(unmapped.state).toBe('unmapped');
    expect(quiet.state).toBe('quiet');
    expect(unmapped.body.fill).toBe('var(--color-fill-2)');
    expect(unmapped.body.stroke).toBe('var(--color-border-3)');
    expect(unmapped.body.strokeDasharray).toBe('4 3');
    expect(quiet.body.fill).toBe('var(--color-bg-1)');
    expect(quiet.body.stroke).toBe('var(--color-border-1)');
    expect(quiet.body.fill).not.toBe(RELATED_TOPOLOGY_VISUAL.card.defaultBody.fill);
    expect(quiet.body.strokeDasharray).toBe('none');
    expect(unmapped.body.fill).not.toBe(quiet.body.fill);
    expect(String(unmapped.body.fill)).not.toMatch(/success|green/i);
    expect(String(unmapped.body.stroke)).not.toMatch(/success|green/i);
    expect(unmapped.badge).toBeNull();
    expect(quiet.badge).toBeNull();
    expect(isRegisteredThemeVar(String(unmapped.body.fill))).toBe(true);
    expect(isRegisteredThemeVar(String(unmapped.body.stroke))).toBe(true);
  });

  it('keeps alerting badge and stroke for mapped noisy nodes', () => {
    const alerting = relatedNodeCardAppearance({
      isCenter: false,
      monitorId: 'mon-2',
      alertCount: 3,
      maxLevel: 'error',
    });
    expect(alerting.state).toBe('alerting');
    expect(alerting.badge).toBe('3');
    expect(alerting.body.stroke).toBe('var(--color-fail)');
    expect(alerting.body.strokeWidth).toBe(ALERT_CARD_STROKE_WIDTH);
  });

  it('is consumed by the graph view so unmapped cards leave the default white shell', () => {
    const graphViewSource = readFileSync(
      resolve(dirname(fileURLToPath(import.meta.url)), '../graphView.tsx'),
      'utf8',
    );
    expect(graphViewSource).toContain('relatedNodeCardAppearance');
    expect(graphViewSource).toContain('...appearance.body');
    expect(graphViewSource).toContain('relatedNodeCardAppearance(node, chrome)');
    expect(graphViewSource).toContain('chrome.edgeLabelFill');
    expect(graphViewSource).toContain('chrome.edgeLabelRectFill');
    expect(graphViewSource).toContain('relatedTopologyGraphChrome');
  });

  it('paints screen-dark cards and labels off the dashboard white shell', () => {
    const unmapped = relatedNodeCardAppearance(
      {
        isCenter: false,
        monitorId: '',
        alertCount: null,
        maxLevel: null,
      },
      RELATED_TOPOLOGY_SCREEN_DARK_CHROME,
    );
    const quiet = relatedNodeCardAppearance(
      {
        isCenter: false,
        monitorId: 'mon-1',
        alertCount: 0,
        maxLevel: null,
      },
      RELATED_TOPOLOGY_SCREEN_DARK_CHROME,
    );
    const center = relatedNodeCardAppearance(
      {
        isCenter: true,
        monitorId: 'mon-1',
        alertCount: 0,
        maxLevel: null,
      },
      RELATED_TOPOLOGY_SCREEN_DARK_CHROME,
    );

    expect(quiet.body.fill).toBe(
      RELATED_TOPOLOGY_SCREEN_DARK_CHROME.cardDefaultBody.fill,
    );
    expect(quiet.body.stroke).toBe(
      RELATED_TOPOLOGY_SCREEN_DARK_CHROME.cardDefaultBody.stroke,
    );
    expect(unmapped.body.fill).toBe(
      RELATED_TOPOLOGY_SCREEN_DARK_CHROME.unmappedFill,
    );
    expect(unmapped.body.strokeDasharray).toBe('4 3');
    expect(center.body.strokeDasharray).toBe('none');
    expect(center.body.stroke).toBe(
      RELATED_TOPOLOGY_SCREEN_DARK_CHROME.cardActiveBody.stroke,
    );
    expect(String(quiet.body.fill)).not.toBe('#ffffff');
    expect(String(quiet.body.fill)).not.toBe(
      RELATED_TOPOLOGY_VISUAL.card.defaultBody.fill,
    );
  });
});
