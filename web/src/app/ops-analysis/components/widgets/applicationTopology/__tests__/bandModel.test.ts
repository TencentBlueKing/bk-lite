import { describe, expect, it } from 'vitest';
import { ALERT_LEVEL_COLORS } from '@/constants/observabilityChart';
import {
  applicationTopologyProcessOverflow,
  applicationTopologyToneColor,
  APPLICATION_TOPOLOGY_LAYOUT,
  APPLICATION_TOPOLOGY_NODE,
  buildApplicationTopologyLayout,
  formatAlertBadge,
  resolveApplicationTopologyHover,
  resolveApplicationTopologyTone,
  visibleApplicationTopologyProcesses,
} from '../bandModel';

const CENTER = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
const HOST = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';
const CACHE = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc';
const HIDDEN = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd';

describe('application topology tone', () => {
  it('keeps unmonitored and quiet nodes apart, and caps the badge', () => {
    expect(resolveApplicationTopologyTone(null, null)).toBe('unknown');
    expect(resolveApplicationTopologyTone(0, null)).toBe('normal');
    expect(resolveApplicationTopologyTone(2, 'critical')).toBe('critical');
    expect(resolveApplicationTopologyTone(1, 'error')).toBe('error');
    expect(resolveApplicationTopologyTone(4, 'info')).toBe('warning');
    expect(formatAlertBadge(null)).toBeNull();
    expect(formatAlertBadge(0)).toBeNull();
    expect(formatAlertBadge(3)).toBe('3');
    expect(formatAlertBadge(100)).toBe('99+');
  });

  it('uses the monitor alert palette for active levels', () => {
    expect(applicationTopologyToneColor('critical')).toBe(ALERT_LEVEL_COLORS.critical);
    expect(applicationTopologyToneColor('error')).toBe(ALERT_LEVEL_COLORS.error);
    expect(applicationTopologyToneColor('warning')).toBe(ALERT_LEVEL_COLORS.warning);
    expect(applicationTopologyToneColor('critical')).not.toBe(applicationTopologyToneColor('error'));
  });
});

describe('application topology bands', () => {
  it('places nodes on CMDB bands and drops unclassified nodes', () => {
    const layout = buildApplicationTopologyLayout({
      centerId: CENTER,
      laneWidth: 900,
      nodes: [
        {
          id: CENTER,
          name: '系统甲',
          model_id: 'system',
          app_topo_layer: 'system',
          alert_count: 3,
          max_level: 'critical',
        },
        {
          id: HOST,
          name: 'host-01',
          model_id: 'host',
          app_topo_layer: 'host',
          alert_count: null,
          max_level: null,
        },
        {
          id: CACHE,
          name: '缓存甲',
          model_id: 'redis',
          category: 'cache',
          app_topo_layer: 'appService',
          monitor_id: 'm-1',
          alert_count: 0,
          max_level: null,
        },
        {
          id: HIDDEN,
          name: '未分类',
          model_id: 'custom',
          app_topo_layer: 'none',
          alert_count: 9,
          max_level: 'critical',
        },
      ],
      links: [
        { id: 'a', source: CENTER, target: HOST },
        { id: 'b', source: HOST, target: CACHE },
        { id: 'c', source: CENTER, target: HIDDEN },
      ],
    });

    const byId = Object.fromEntries(layout.nodes.map((node) => [node.id, node]));
    expect(layout.bands.map((band) => band.key)).toEqual([
      'root',
      'service',
      'host',
      'appService',
      'infrastructure',
    ]);
    expect(layout.bands.find((band) => band.key === 'service')?.empty).toBe(true);
    expect(layout.bands.find((band) => band.key === 'infrastructure')?.empty).toBe(true);
    expect(byId[CENTER].layer).toBe('root');
    expect(byId[CENTER].modelName).toBe('system');
    expect(byId[CENTER].tone).toBe('critical');
    expect(byId[CENTER].badge).toBe('3');
    expect(byId[HOST].layer).toBe('host');
    expect(byId[HOST].tone).toBe('unknown');
    expect(byId[HOST].badge).toBeNull();
    expect(byId[CACHE].layer).toBe('appService');
    expect(byId[CACHE].tone).toBe('normal');
    expect(byId[HIDDEN]).toBeUndefined();
    expect(layout.edges.map((edge) => edge.id)).toEqual(['a', 'b']);
  });

  it('grows only hosts that have monitor processes and starts edges at the new bottom', () => {
    const layout = buildApplicationTopologyLayout({
      centerId: CENTER,
      laneWidth: 900,
      nodes: [
        {
          id: CENTER,
          name: '系统甲',
          model_id: 'system',
          app_topo_layer: 'system',
        },
        {
          id: HOST,
          name: 'host-01',
          model_id: 'host',
          app_topo_layer: 'host',
          processes: [{ id: 'proc-java', name: 'java', alert_count: 1, max_level: 'critical' }],
          process_overflow: 2,
        },
        {
          id: CACHE,
          name: 'redis-01',
          model_id: 'redis',
          app_topo_layer: 'appService',
        },
      ],
      links: [{ id: 'down', source: HOST, target: CACHE }],
    });
    const byId = Object.fromEntries(layout.nodes.map((node) => [node.id, node]));
    expect(byId[HOST].boxHeight).toBe(APPLICATION_TOPOLOGY_NODE.height + 28);
    expect(byId[CACHE].boxHeight).toBe(APPLICATION_TOPOLOGY_NODE.height);
    expect(byId[CENTER].boxHeight).toBe(APPLICATION_TOPOLOGY_NODE.height);
    const edge = layout.edges.find((item) => item.id === 'down');
    expect(edge?.points[0]?.y).toBe(byId[HOST].y + byId[HOST].boxHeight);
  });

  it('keeps the last slot for +N when more than 12 processes arrive', () => {
    const processes = Array.from({ length: 12 }, (_, index) => ({
      id: `p${index}`,
      name: `p${index}`,
      alert_count: 0,
      max_level: null,
    }));
    expect(visibleApplicationTopologyProcesses(processes, 2)).toHaveLength(11);
    expect(applicationTopologyProcessOverflow(processes, 2)).toBe(3);
    expect(visibleApplicationTopologyProcesses(processes, 0)).toHaveLength(12);
    expect(applicationTopologyProcessOverflow(processes.slice(0, 11), 3)).toBe(3);
  });

  it('keeps catalog model display names on band nodes', () => {
    const layout = buildApplicationTopologyLayout({
      centerId: CENTER,
      laneWidth: 900,
      nodes: [
        {
          id: CENTER,
          name: 'app',
          model_id: 'system',
          model_name: '应用系统',
          app_topo_layer: 'system',
        },
        {
          id: HOST,
          name: 'ops-portal',
          model_id: 'application',
          model_name: '应用',
          app_topo_layer: 'service',
        },
      ],
      links: [],
    });
    const byId = Object.fromEntries(layout.nodes.map((node) => [node.id, node]));
    expect(byId[CENTER].modelName).toBe('应用系统');
    expect(byId[HOST].modelName).toBe('应用');
  });

  it('labels associations and bends edges that skip a layer', () => {
    const layout = buildApplicationTopologyLayout({
      centerId: CENTER,
      laneWidth: 900,
      nodes: [
        { id: CENTER, name: '系统甲', model_id: 'system', app_topo_layer: 'system' },
        { id: HOST, name: 'host-01', model_id: 'host', app_topo_layer: 'host' },
      ],
      links: [{ id: 'contains-link', source: CENTER, target: HOST, asst_id: 'contains' }],
    });
    const edge = layout.edges.find((item) => item.id === 'contains-link');
    expect(edge?.label).toBe('contains ↓');
    expect(edge?.points.length).toBeGreaterThan(2);
    expect(edge?.markerEnd).toBe(true);
    expect(edge?.sourceId).toBe(CENTER);
    expect(edge?.targetId).toBe(HOST);
    const service = layout.bands.find((band) => band.key === 'service');
    const host = layout.bands.find((band) => band.key === 'host');
    expect(host && service ? host.top - (service.top + service.height) : 0).toBe(
      APPLICATION_TOPOLOGY_LAYOUT.layerGap,
    );
  });

  it('folds same-row relations under the cards', () => {
    const nodes = [
      { id: 'app', name: '应用', model_id: 'application', app_topo_layer: 'service' as const },
      { id: 'kafka', name: 'kafka', model_id: 'kafka', app_topo_layer: 'appService' as const },
      { id: 'mon', name: 'mon', model_id: 'mongodb', app_topo_layer: 'appService' as const },
      { id: 'mongo', name: 'mongo', model_id: 'mongodb', app_topo_layer: 'appService' as const },
    ];
    const layout = buildApplicationTopologyLayout({
      centerId: 'app',
      laneWidth: 1200,
      nodes,
      links: [
        { id: 'k-m', source: 'kafka', target: 'mon', asst_id: 'connect' },
        { id: 'k-g', source: 'kafka', target: 'mongo', asst_id: 'connect' },
      ],
    });
    const byId = Object.fromEntries(layout.nodes.map((node) => [node.id, node]));
    expect(byId.kafka.y).toBe(byId.mon.y);
    expect(byId.mon.y).toBe(byId.mongo.y);
    const bottom = byId.kafka.y + APPLICATION_TOPOLOGY_NODE.height;
    const near = layout.edges.find((edge) => edge.id === 'k-m');
    const far = layout.edges.find((edge) => edge.id === 'k-g');
    expect(near?.label).toBe('connect →');
    expect(far?.label).toBe('connect →');
    [near, far].forEach((edge) => {
      expect(edge?.points).toHaveLength(4);
      expect(edge?.points[0].y).toBe(bottom);
      expect(edge?.points[3].y).toBe(bottom);
      expect(edge?.points[1].y).toBeGreaterThan(bottom);
      expect(edge?.points[2].y).toBe(edge?.points[1].y);
      expect(edge?.points[0].x).toBe(edge?.points[1].x);
      expect(edge?.points[3].x).toBe(edge?.points[2].x);
    });
    expect(far && near ? far.points[1].y : 0).toBeGreaterThan(near?.points[1].y || 0);
    expect(far?.points[1].x).toBeLessThan(byId.mon.x);
    expect(far?.points[2].x).toBeGreaterThan(byId.mon.x + APPLICATION_TOPOLOGY_NODE.width);
    const plain = buildApplicationTopologyLayout({
      centerId: 'app',
      laneWidth: 1200,
      nodes,
      links: [],
    });
    const peerBand = layout.bands.find((band) => band.key === 'appService');
    const plainBand = plain.bands.find((band) => band.key === 'appService');
    expect(peerBand && plainBand ? peerBand.height : 0).toBeGreaterThan(plainBand?.height || 0);
  });
});

const SYSTEM_AND_SERVICE = [
  { id: CENTER, name: '系统甲', model_id: 'system', app_topo_layer: 'system' },
  { id: HOST, name: '订单服务', model_id: 'application', app_topo_layer: 'service' },
];

describe('application topology expand depth', () => {
  it('keeps every band when depth is omitted or outside 1-5', () => {
    [undefined, 0, 6, 1.5].forEach((depth) => {
      const layout = buildApplicationTopologyLayout({
        centerId: CENTER,
        laneWidth: 900,
        depth,
        nodes: SYSTEM_AND_SERVICE,
        links: [{ id: 'a', source: CENTER, target: HOST }],
      });
      expect(layout.bands.map((band) => band.key)).toEqual([
        'root',
        'service',
        'host',
        'appService',
        'infrastructure',
      ]);
    });
  });

  it('hides empty bands beyond depth 1 and keeps system plus service', () => {
    const layout = buildApplicationTopologyLayout({
      centerId: CENTER,
      laneWidth: 900,
      depth: 1,
      nodes: SYSTEM_AND_SERVICE,
      links: [{ id: 'a', source: CENTER, target: HOST }],
    });
    expect(layout.bands.map((band) => band.key)).toEqual(['root', 'service']);
    const last = layout.bands[layout.bands.length - 1];
    expect(last.key).toBe('service');
    expect(layout.height).toBe(last.top + last.height + 8);
  });

  it('hides empty appService and infrastructure beyond depth 2', () => {
    const layout = buildApplicationTopologyLayout({
      centerId: CENTER,
      laneWidth: 900,
      depth: 2,
      nodes: [
        ...SYSTEM_AND_SERVICE,
        { id: CACHE, name: 'host-01', model_id: 'host', app_topo_layer: 'host' },
      ],
      links: [
        { id: 'a', source: CENTER, target: HOST },
        { id: 'b', source: HOST, target: CACHE },
      ],
    });
    expect(layout.bands.map((band) => band.key)).toEqual(['root', 'service', 'host']);
    const last = layout.bands[layout.bands.length - 1];
    expect(last.key).toBe('host');
    expect(layout.height).toBe(last.top + last.height + 8);
  });

  it('hides empty infrastructure beyond depth 3', () => {
    const layout = buildApplicationTopologyLayout({
      centerId: CENTER,
      laneWidth: 900,
      depth: 3,
      nodes: [
        ...SYSTEM_AND_SERVICE,
        { id: CACHE, name: 'host-01', model_id: 'host', app_topo_layer: 'host' },
        { id: HIDDEN, name: 'redis-01', model_id: 'redis', app_topo_layer: 'appService' },
      ],
      links: [],
    });
    expect(layout.bands.map((band) => band.key)).toEqual([
      'root',
      'service',
      'host',
      'appService',
    ]);
    const last = layout.bands[layout.bands.length - 1];
    expect(last.key).toBe('appService');
    expect(layout.height).toBe(last.top + last.height + 8);
  });

  it('shows all five bands at depth 4 and 5', () => {
    [4, 5].forEach((depth) => {
      const layout = buildApplicationTopologyLayout({
        centerId: CENTER,
        laneWidth: 900,
        depth,
        nodes: SYSTEM_AND_SERVICE,
        links: [{ id: 'a', source: CENTER, target: HOST }],
      });
      expect(layout.bands.map((band) => band.key)).toEqual([
        'root',
        'service',
        'host',
        'appService',
        'infrastructure',
      ]);
    });
  });

  it('keeps a deeper band that still has nodes after a cross-layer hop', () => {
    const layout = buildApplicationTopologyLayout({
      centerId: CENTER,
      laneWidth: 900,
      depth: 1,
      nodes: [
        ...SYSTEM_AND_SERVICE,
        { id: CACHE, name: 'host-01', model_id: 'host', app_topo_layer: 'host' },
      ],
      links: [{ id: 'cross', source: CENTER, target: CACHE }],
    });
    expect(layout.bands.map((band) => band.key)).toEqual(['root', 'service', 'host']);
    expect(layout.nodes.map((node) => node.id).sort()).toEqual([CACHE, CENTER, HOST].sort());
    const last = layout.bands[layout.bands.length - 1];
    expect(last.key).toBe('host');
    expect(layout.height).toBe(last.top + last.height + 8);
  });
});

describe('application topology hover', () => {
  const edges = [
    { id: 'system-service', sourceId: 'system', targetId: 'service' },
    { id: 'service-host', sourceId: 'service', targetId: 'host' },
  ];

  it('lights both ends and the relationship when the line is hovered', () => {
    const focus = resolveApplicationTopologyHover({ kind: 'edge', id: 'system-service' }, edges);
    expect([...focus.nodeIds].sort()).toEqual(['service', 'system']);
    expect([...focus.edgeIds]).toEqual(['system-service']);
  });

  it('lights the node, the lines that touch it, and the nodes on the other end', () => {
    const focus = resolveApplicationTopologyHover({ kind: 'node', id: 'service' }, edges);
    expect([...focus.nodeIds].sort()).toEqual(['host', 'service', 'system']);
    expect([...focus.edgeIds].sort()).toEqual(['service-host', 'system-service']);
  });
});
