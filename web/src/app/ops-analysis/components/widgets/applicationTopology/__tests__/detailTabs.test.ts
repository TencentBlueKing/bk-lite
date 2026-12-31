import { describe, expect, it } from 'vitest';
import {
  hostHasProcessAlerts,
  resolveApplicationTopologyDetailTab,
  resolveApplicationTopologyDetailTabLabelKey,
  resolveApplicationTopologyDetailTabs,
  resolveProcessAlertTarget,
} from '../detailPanel';

describe('application topology detail tabs', () => {
  it('hides a tab when that module is not declared', () => {
    expect(resolveApplicationTopologyDetailTabs({
      shareMode: false,
      baseInfoDeclared: true,
      monitorViewDeclared: false,
      alertListDeclared: true,
      processAlertsAvailable: true,
    })).toEqual(['cmdb', 'alerts', 'processAlerts']);
  });

  it('adds process alerts only when that host has monitor processes', () => {
    expect(resolveApplicationTopologyDetailTabs({
      shareMode: false,
      baseInfoDeclared: true,
      monitorViewDeclared: true,
      alertListDeclared: true,
      processAlertsAvailable: true,
    })).toEqual(['cmdb', 'monitor', 'alerts', 'processAlerts']);
    expect(resolveApplicationTopologyDetailTabs({
      shareMode: false,
      baseInfoDeclared: true,
      monitorViewDeclared: true,
      alertListDeclared: true,
      processAlertsAvailable: false,
    })).toEqual(['cmdb', 'monitor', 'alerts']);
  });

  it('opens no module tabs in share mode', () => {
    expect(resolveApplicationTopologyDetailTabs({
      shareMode: true,
      baseInfoDeclared: true,
      monitorViewDeclared: true,
      alertListDeclared: true,
      processAlertsAvailable: true,
    })).toEqual([]);
  });

  it('opens the monitor tab when a process is selected', () => {
    expect(resolveApplicationTopologyDetailTab({
      tabs: ['cmdb', 'monitor', 'alerts'],
      processSelected: true,
    })).toBe('monitor');
  });

  it('keeps the first tab when the host card itself is selected', () => {
    expect(resolveApplicationTopologyDetailTab({
      tabs: ['cmdb', 'monitor', 'alerts', 'processAlerts'],
      processSelected: false,
    })).toBe('cmdb');
  });

  it('treats only a monitored host with processes as having a process alert list', () => {
    const host = {
      layer: 'host',
      monitorId: 'host-1',
      processes: [{ id: 'proc-1' }],
      processOverflow: 0,
    };
    expect(hostHasProcessAlerts(host)).toBe(true);
    expect(hostHasProcessAlerts({ ...host, processes: [], processOverflow: 3 })).toBe(true);
    expect(hostHasProcessAlerts({ ...host, processes: [], processOverflow: 0 })).toBe(false);
    expect(hostHasProcessAlerts({ ...host, monitorId: '' })).toBe(false);
    expect(hostHasProcessAlerts({ ...host, layer: 'service' })).toBe(false);
  });

  it('labels the alerts tab as host alerts when process alerts are also shown', () => {
    expect(resolveApplicationTopologyDetailTabLabelKey(
      'alerts',
      ['cmdb', 'monitor', 'alerts', 'processAlerts'],
    )).toBe('dashboard.applicationTopologyHostAlertTab');
  });

  it('labels the alerts tab as generic alerts when process alerts are absent', () => {
    expect(resolveApplicationTopologyDetailTabLabelKey(
      'alerts',
      ['cmdb', 'monitor', 'alerts'],
    )).toBe('dashboard.applicationTopologyAlertTab');
  });

  it('scopes one process by its instance id and every process by the host', () => {
    expect(resolveProcessAlertTarget({
      hostMonitorId: "('host',)",
      processId: "('host', 'nginx')",
    })).toEqual({
      monitorId: "('host', 'nginx')",
      processHostId: '',
    });
    expect(resolveProcessAlertTarget({
      hostMonitorId: "('host',)",
      processId: '',
    })).toEqual({
      monitorId: "('host',)",
      processHostId: "('host',)",
    });
  });
});
