import { describe, expect, it } from 'vitest';

import { ACCESS_DASHBOARD_CONFIG as access } from '../../../access/config';
import { CONSOLE_SERVER_DASHBOARD_CONFIG as consoleServer } from '../../../console_server/config';
import { NETWORK_SERVICE_DASHBOARD_CONFIG as networkService } from '../../../network_service/config';
import { TRANSMISSION_DASHBOARD_CONFIG as transmission } from '../../../transmission/config';
import { VOICE_GATEWAY_DASHBOARD_CONFIG as voiceGateway } from '../../../voice_gateway/config';
import { WIRELESS_DASHBOARD_CONFIG as wireless } from '../../../wireless/config';

describe('SNMP interface traffic dashboards', () => {
  const devices = [access, consoleServer, networkService, transmission, voiceGateway, wireless];

  it.each(devices)('queries its own $routeKey collection and preserves counter fallback', (config) => {
    expect(config.collectionStatusQuery).toBe(
      `count({instance_type='${config.routeKey}', __$labels__}) by (instance_id)`
    );
    const [uptime, incoming, outgoing] = config.metrics;
    expect(uptime.query).toBe('sum(snmp_uptime{__$labels__} / 100) by (instance_id)');
    expect(incoming.query).toMatch(/ifHCInOctets.* or .*ifInOctets/);
    expect(outgoing.query).toMatch(/ifHCOutOctets.* or .*ifOutOctets/);
    expect(config.summaryCards.map((card) => card.metric)).toEqual([
      uptime.name, incoming.name, outgoing.name
    ]);
    expect(config.charts[0].series.map((series) => series.metric)).toEqual([
      incoming.name, outgoing.name
    ]);
  });

  it('keeps device descriptions and editable metric objects separate', () => {
    expect(access.metrics[0].description).toContain('接入设备');
    expect(networkService.metrics[1].description).toContain('HC 计数器');
    expect(wireless.metrics[1].description).toContain('ifHCInOctets');
    expect(new Set(devices.map((config) => config.metrics[0])).size).toBe(devices.length);
    expect(new Set(devices.map((config) => config.charts[0])).size).toBe(devices.length);
  });
});
