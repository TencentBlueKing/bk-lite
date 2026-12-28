import { describe, expect, it } from 'vitest';
import { ObjectItem } from '@/app/monitor/types';
import {
  getAssetSearchPlaceholderKey,
  getAssetSearchWidthClass
} from '@/app/monitor/utils/assetSearchPlaceholder';

const object = (overrides: Partial<ObjectItem> & Pick<ObjectItem, 'name'>): ObjectItem =>
  ({ id: 1, type: 'OS', ...overrides }) as ObjectItem;

describe('getAssetSearchPlaceholderKey', () => {
  it('uses name and IP for ordinary objects', () => {
    expect(getAssetSearchPlaceholderKey(object({ name: 'Host' }))).toBe(
      'monitor.views.searchPlaceholderDefault'
    );
    expect(
      getAssetSearchPlaceholderKey(
        object({
          name: 'Mysql',
          instance_summary_columns: [{ fact: 'asset.ip', title: 'monitor.views.assetIp' }]
        })
      )
    ).toBe('monitor.views.searchPlaceholderDefault');
  });

  it('adds probe node and target for probe objects', () => {
    expect(
      getAssetSearchPlaceholderKey(
        object({
          name: 'Website',
          instance_summary_columns: [
            { fact: 'collector.nodes', title: 'monitor.views.probeNodes' },
            { fact: 'probe.target', title: 'monitor.views.probeTarget' }
          ]
        })
      )
    ).toBe('monitor.views.searchPlaceholderProbe');
    expect(getAssetSearchPlaceholderKey(object({ name: 'Ping' }))).toBe(
      'monitor.views.searchPlaceholderProbe'
    );
    expect(getAssetSearchPlaceholderKey(object({ name: 'TCPPort' }))).toBe(
      'monitor.views.searchPlaceholderProbe'
    );
  });

  it('adds process name, host name and host IP for Process', () => {
    expect(getAssetSearchPlaceholderKey(object({ name: 'Process' }))).toBe(
      'monitor.views.searchPlaceholderProcess'
    );
  });
});

describe('getAssetSearchWidthClass', () => {
  it('keeps ordinary name and IP search at w-60', () => {
    expect(getAssetSearchWidthClass(object({ name: 'Host' }))).toBe('w-60');
    expect(
      getAssetSearchWidthClass(
        object({
          name: 'Mysql',
          instance_summary_columns: [{ fact: 'asset.ip', title: 'monitor.views.assetIp' }]
        })
      )
    ).toBe('w-60');
  });

  it('uses w-80 for process and probe multi-field search', () => {
    expect(getAssetSearchWidthClass(object({ name: 'Process' }))).toBe('w-80');
    expect(getAssetSearchWidthClass(object({ name: 'Ping' }))).toBe('w-80');
    expect(getAssetSearchWidthClass(object({ name: 'Website' }))).toBe('w-80');
    expect(getAssetSearchWidthClass(object({ name: 'TCPPort' }))).toBe('w-80');
  });
});
