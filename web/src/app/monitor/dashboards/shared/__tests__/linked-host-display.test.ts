import { describe, expect, it } from 'vitest';
import en from '../../../locales/en.json';
import zh from '../../../locales/zh.json';

import {
  describeInstanceHostLine,
  hostDisplayName,
  hostHoverTitle,
  hostIdentityLines,
  isBareHostAddress,
  linkedHostHoverIp,
  type LinkedHostCandidate
} from '../linked-host';

const host = (
  name: string,
  ip: string,
  nodeId = 'node-a'
): LinkedHostCandidate => ({
  instanceId: nodeId,
  name,
  nodeId,
  ip,
  instanceIdValues: [nodeId],
  instanceIdKeys: ['instance_id'],
  monitorObjectId: '1'
});

describe('linked host display name', () => {
  it('keeps a hostname that merely contains an address', () => {
    expect(isBareHostAddress('k8s-node-10.10.26.213')).toBe(false);
    expect(hostDisplayName('k8s-node-10.10.26.213')).toBe('k8s-node-10.10.26.213');
  });

  it('drops a bare IP or IP:port and unwraps a trailing address', () => {
    expect(hostDisplayName('10.10.26.213')).toBe('');
    expect(hostDisplayName('10.10.26.213:80')).toBe('');
    expect(hostDisplayName('web-01 (10.0.0.1:9100)')).toBe('web-01');
    expect(hostDisplayName('--')).toBe('');
  });

  it('shows the hostname on the second line and the IP on hover', () => {
    const line = describeInstanceHostLine(
      { nodeId: 'node-a', ip: '10.10.26.213' },
      [host('k8s-node-10.10.26.213', '10.10.26.213')]
    );
    expect(line.hostName).toBe('k8s-node-10.10.26.213');
    expect(line.address).toBe('10.10.26.213');
    expect(line.hostName).not.toBe(line.address);
    expect(hostHoverTitle(line.hostName, line.address)).toBe('主机名：k8s-node-10.10.26.213\nIP：10.10.26.213');
    expect(hostIdentityLines('web-01', '')).toEqual([{ field: 'hostname', text: '主机名：web-01' }]);
    expect(hostIdentityLines('', '10.0.0.1')).toEqual([{ field: 'ip', text: 'IP：10.0.0.1' }]);
    expect(hostIdentityLines('web-01', 'web-01').map((item) => item.field)).toEqual(['hostname', 'ip']);
    expect(hostIdentityLines('web-01', '10.0.0.1', { hostname: 'Hostname: ', ip: 'IP: ' })).toEqual([
      { field: 'hostname', text: 'Hostname: web-01' },
      { field: 'ip', text: 'IP: 10.0.0.1' }
    ]);
    expect(hostIdentityLines('  ', '  ')).toEqual([]);
    expect(zh.monitor.dashboards.text.hostIdentityName).toBe('主机名：');
    expect(zh.monitor.dashboards.text.hostIdentityIp).toBe('IP：');
    expect(en.monitor.dashboards.text.hostIdentityName).toBe('Hostname: ');
    expect(en.monitor.dashboards.text.hostIdentityIp).toBe('IP: ');
    expect(en.monitor.dashboards.text.hostIdentityName.startsWith('Host:')).toBe(false);
  });

  it('does not invent a second line from a bare IP when the host has no name', () => {
    const line = describeInstanceHostLine(
      { nodeId: 'node-a', ip: '10.10.26.213' },
      [host('10.10.26.213', '10.10.26.213')]
    );
    expect(line.hostName).toBe('');
    expect(line.address).toBe('10.10.26.213');
  });

  it('omits the second line when nothing matches, and still hovers the instance IP', () => {
    const line = describeInstanceHostLine(
      { nodeId: 'missing', ip: '192.0.2.9' },
      [host('web-01', '10.0.0.1', 'node-b')]
    );
    expect(line.hostName).toBe('');
    expect(line.address).toBe('192.0.2.9');
    expect(linkedHostHoverIp(null, '')).toBe('');
  });

  it('does not replace the hostname with IP:port', () => {
    const line = describeInstanceHostLine(
      { nodeId: 'node-a', ip: '10.0.0.1', hostName: '10.0.0.1:9100' },
      [host('web-01', '10.0.0.1')]
    );
    expect(line.hostName).toBe('web-01');
    expect(line.address).toBe('10.0.0.1');
    expect(line.hostName).not.toContain(':');
  });
});
