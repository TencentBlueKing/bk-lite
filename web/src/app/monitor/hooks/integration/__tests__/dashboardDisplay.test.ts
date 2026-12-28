import { describe, expect, it } from 'vitest';
import { normalizeDashboardDisplay } from '../configContracts';
import { useNodeConfig as k3sNode } from '../objects/k3s/node';
import { useNodeConfig as k8sNode } from '../objects/k8s/node';
import { useHostConfig as hostConfig } from '../objects/os/host';
import { useMysqlConfig as mysqlConfig } from '../objects/database/mysql';
import { useRouterConfig as routerConfig } from '../objects/networkDevice/router';
import { useAccessConfig as accessConfig } from '../objects/networkDevice/access';
import { useConsoleServerConfig as consoleConfig } from '../objects/networkDevice/consoleServer';
import { useSwitchConfig as switchConfig } from '../objects/networkDevice/switch';

const configs = { router: routerConfig, access: accessConfig, console: consoleConfig };

describe('实例概览的默认指标', () => {
  it('主机磁盘保留旧排序，MySQL 同一指标可有两种显示方式', () => {
    const host = normalizeDashboardDisplay(hostConfig().dashboardDisplay);
    expect(host[2]).toMatchObject({ indexId: 'disk_used_percent', sortIndex: 6, displayDimension: ['device'] });
    const mysql = normalizeDashboardDisplay(mysqlConfig().dashboardDisplay);
    expect(mysql.filter((item) => item.indexId === 'mysql_queries_rate').map((item) => item.displayType))
      .toEqual(['single', 'lineChart']);
  });

  it.each([
    ['router', ['ifInErrors', 'ifOutErrors', 'ifInUcastPkts', 'ifOutUcastPkts', 'ifInOctets', 'ifOutOctets']],
    ['access', ['ifHCInOctets', 'ifHCOutOctets']],
    ['console', ['ifInOctets', 'ifOutOctets']]
  ] as const)('%s 接口表请求对应的计数器，保留字段顺序', (name, counters) => {
    const metrics = normalizeDashboardDisplay(configs[name]().dashboardDisplay);
    expect(metrics.find((m) => m.indexId === 'interfaces')).toMatchObject({
      displayType: 'multipleIndexsTable',
      displayDimension: ['ifOperStatus', 'ifHighSpeed', ...counters],
      style: { width: '100%', height: '400px' }
    });
  });

  it('不同对象的指标、维度和负载区间可以独立修改', () => {
    const node = k8sNode().dashboardDisplay;
    const k3s = k3sNode().dashboardDisplay;
    const router = routerConfig().dashboardDisplay;
    const networkSwitch = switchConfig().dashboardDisplay;
    expect(node).toEqual(k3s);
    expect(node[1].segments).not.toBe(k3s[1].segments);
    expect(node[1].style).not.toBe(k3s[1].style);
    expect(router.at(-1)?.displayDimension).not.toBe(networkSwitch.at(-1)?.displayDimension);
  });
});
