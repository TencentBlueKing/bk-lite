import { describe, expect, it } from 'vitest';
import { formatDiscoveryTargets, formatRangeOrAssets } from '../taskTargets';

const selectedData = [{ inst_uuid: 'host-1', ip_addr: '10.0.0.1', name: 'server' }];
const asset = { collectionType: 'asset' as const, selectedData };
const host = { collectionType: 'host' as const, selectedData };
const ip = { collectionType: 'ip' as const, selectedData };

describe('formatDiscoveryTargets', () => {
  it.each(['host', 'script', 'hyperv'] as const)('allows an empty IP range for %s', (task) => {
    expect(formatDiscoveryTargets(ip, {}, task)).toEqual({ ip_range: '', instances: [] });
    expect(formatDiscoveryTargets(ip, { ipRange: ['10.0.0.1', '10.0.0.2'] }, task)).toEqual({
      ip_range: '10.0.0.1-10.0.0.2',
      instances: [],
    });
  });

  it('keeps the existing required range contract for other protocols', () => {
    expect(() => formatRangeOrAssets(ip, {})).toThrow(TypeError);
  });

  it('keeps full assets only for a host task targeting assets', () => {
    expect(formatDiscoveryTargets(asset, {}, 'host').instances).toBe(selectedData);
    expect(formatDiscoveryTargets(host, {}, 'host').instances).toEqual([{ inst_uuid: 'host-1' }]);
    expect(formatDiscoveryTargets(asset, {}, 'hyperv').instances).toEqual([{ inst_uuid: 'host-1' }]);
    expect(formatDiscoveryTargets(asset, {}, 'script').instances).toEqual([
      { inst_uuid: 'host-1', ip_addr: '10.0.0.1' },
    ]);
  });
});
