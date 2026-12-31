import { describe, expect, it } from 'vitest';

import {
  resolveRelatedTopologyDetailStatus,
  resolveRelatedTopologyDetailTab,
  resolveRelatedTopologyDetailTabs,
} from '../detailPanel';

const declaredAll = {
  shareMode: false,
  baseInfoDeclared: true,
  monitorViewDeclared: true,
  alertListDeclared: true,
  monitorId: 'host-1',
  instUuid: 'asset-1',
};

describe('related topology detail tabs', () => {
  it('opens no module tabs in share mode', () => {
    expect(resolveRelatedTopologyDetailTabs({
      ...declaredAll,
      shareMode: true,
    })).toEqual([]);
  });

  it('includes each declared tab when the node has the matching stable id', () => {
    expect(resolveRelatedTopologyDetailTabs(declaredAll)).toEqual([
      'cmdb',
      'monitor',
      'alerts',
    ]);
  });

  it('hides a tab when that module is not declared', () => {
    expect(resolveRelatedTopologyDetailTabs({
      ...declaredAll,
      monitorViewDeclared: false,
    })).toEqual(['cmdb', 'alerts']);
    expect(resolveRelatedTopologyDetailTabs({
      ...declaredAll,
      baseInfoDeclared: false,
      alertListDeclared: false,
    })).toEqual(['monitor']);
  });

  it('hides monitor and alert tabs when the node has no monitor id', () => {
    expect(resolveRelatedTopologyDetailTabs({
      ...declaredAll,
      monitorId: '',
    })).toEqual(['cmdb']);
  });

  it('hides the cmdb tab when the node has no instance id', () => {
    expect(resolveRelatedTopologyDetailTabs({
      ...declaredAll,
      instUuid: '',
    })).toEqual(['monitor', 'alerts']);
  });

  it('opens alerts when the node has active alerts', () => {
    expect(resolveRelatedTopologyDetailTab({
      tabs: ['cmdb', 'monitor', 'alerts'],
      alertCount: 2,
    })).toBe('alerts');
  });

  it('opens cmdb when the node is quiet, uncounted, or unmonitored', () => {
    expect(resolveRelatedTopologyDetailTab({
      tabs: ['cmdb', 'monitor', 'alerts'],
      alertCount: 0,
    })).toBe('cmdb');
    expect(resolveRelatedTopologyDetailTab({
      tabs: ['cmdb', 'monitor', 'alerts'],
      alertCount: null,
    })).toBe('cmdb');
    expect(resolveRelatedTopologyDetailTab({
      tabs: ['cmdb'],
      alertCount: 3,
    })).toBe('cmdb');
  });

  it('falls back to the first available tab when cmdb is missing', () => {
    expect(resolveRelatedTopologyDetailTab({
      tabs: ['monitor', 'alerts'],
      alertCount: 0,
    })).toBe('monitor');
    expect(resolveRelatedTopologyDetailTab({
      tabs: ['monitor'],
      alertCount: 4,
    })).toBe('monitor');
  });
});

describe('related topology detail summary', () => {
  it('shows unmonitored status without a healthy count', () => {
    expect(resolveRelatedTopologyDetailStatus({
      monitorId: '',
      alertCount: 0,
      maxLevel: null,
    })).toEqual({
      kind: 'unmonitored',
      count: null,
      level: null,
    });
    expect(resolveRelatedTopologyDetailStatus({
      monitorId: '',
      alertCount: null,
      maxLevel: 'critical',
    }).kind).toBe('unmonitored');
  });

  it('shows quiet or alerting status only after the node is monitored', () => {
    expect(resolveRelatedTopologyDetailStatus({
      monitorId: 'host-1',
      alertCount: 0,
      maxLevel: null,
    })).toEqual({
      kind: 'quiet',
      count: 0,
      level: null,
    });
    expect(resolveRelatedTopologyDetailStatus({
      monitorId: 'host-1',
      alertCount: 3,
      maxLevel: 'critical',
    })).toEqual({
      kind: 'alerting',
      count: 3,
      level: 'critical',
    });
  });
});
