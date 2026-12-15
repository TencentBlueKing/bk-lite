import { describe, expect, it } from 'vitest';
import {
  resolveApplicationTopologyDetailTab,
  resolveApplicationTopologyDetailTabs,
} from '../detailPanel';

describe('application topology detail tabs', () => {
  it('hides a tab when that module is not declared', () => {
    expect(resolveApplicationTopologyDetailTabs({
      shareMode: false,
      baseInfoDeclared: true,
      monitorViewDeclared: false,
      alertListDeclared: true,
    })).toEqual(['cmdb', 'alerts']);
  });

  it('opens no module tabs in share mode', () => {
    expect(resolveApplicationTopologyDetailTabs({
      shareMode: true,
      baseInfoDeclared: true,
      monitorViewDeclared: true,
      alertListDeclared: true,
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
      tabs: ['cmdb', 'monitor', 'alerts'],
      processSelected: false,
    })).toBe('cmdb');
  });
});
