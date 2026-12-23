import { describe, expect, it } from 'vitest';
import { PROCESS_DASHBOARD_CONFIG } from '../../process/config';
import { HOST_DASHBOARD_CONFIG } from '../config';
import {
  HOST_DISK_ENTITY_QUERIES,
  HOST_GPU_ENTITY_QUERIES,
  HOST_NET_ENTITY_QUERIES,
  HOST_PROCESS_ENTITY_QUERIES,
  HOST_TOP_QUERIES
} from '../queries';

const host = new Map(HOST_DASHBOARD_CONFIG.metrics.map((metric) => [metric.name, metric]));

describe('主机总览和明细使用相同采集源', () => {
  it('容量按挂载点识别，磁盘读写按设备识别', () => {
    const disk = Object.fromEntries(HOST_DISK_ENTITY_QUERIES.map(item => [item.key, item]));
    expect(disk.disk_total.labelKeys).toEqual(['path', 'mount', 'device', 'fstype']);
    expect(disk.disk_free.labelKeys).toEqual(disk.disk_total.labelKeys);
    expect(disk.disk_read_latency.labelKeys).toEqual(['name', 'device']);
    expect(disk.diskio_reads_rate.labelKeys).toEqual(disk.disk_read_latency.labelKeys);
    expect(disk.disk_total.query).toContain('host_disk_total_bytes{');
    expect(disk.disk_free.query).toContain('host_disk_free_bytes{');
  });

  it('磁盘和网卡吞吐在总览按主机求和，明细保留设备维度', () => {
    const rates = [...HOST_DISK_ENTITY_QUERIES, ...HOST_NET_ENTITY_QUERIES]
      .filter(({ key }) => key.endsWith('_rate') && host.has(key));
    expect(rates).toHaveLength(6);
    for (const { key, query } of rates) {
      expect(host.get(key)?.query).toBe(`sum by (instance_id) (${query})`);
      expect(query).toContain('config_type="windows_wmi"');
      if (key.startsWith('diskio')) {
        expect(query.split(' or ').at(-1)).toMatch(/^diskio_\w+_bytes_gauge\{.*config_type=~/);
      }
    }
  });

  it('最大值只在主机总览取，磁盘排行保留挂载点，GPU 明细保留卡号', () => {
    const usage = HOST_DISK_ENTITY_QUERIES.find(({ key }) => key === 'disk_used_percent');
    expect(host.get('disk_used_percent')?.query).toBe(`max by (instance_id) (${usage?.query})`);
    expect(HOST_TOP_QUERIES[0].query).toContain(`max by (path, device) (${usage?.query})`);
    for (const { key, query, labelKeys } of HOST_GPU_ENTITY_QUERIES) {
      expect(labelKeys).toContain('index');
      expect(host.get(key)?.query).toBe(`max by (instance_id) (${query})`);
    }
  });

  it('两种进程视图共享单位和采集回退，只有主机明细按匹配规则区分同名进程', () => {
    for (const { key, query, unit, labelKeys } of HOST_PROCESS_ENTITY_QUERIES) {
      const metric = PROCESS_DASHBOARD_CONFIG.metrics.find((item) => item.name === key);
      expect(labelKeys).toEqual(['process_name', 'pattern']);
      expect(query).toContain('by (instance_id, process_name, pattern)');
      expect(metric?.query).toBe(query.replaceAll(', pattern)', ')'));
      expect(metric?.unit).toBe(unit);
    }
    expect(HOST_PROCESS_ENTITY_QUERIES.some(({ key }) => key === 'process_port_alive')).toBe(false);
  });

  it('保留 Linux 限定的 CPU 分项和负载', () => {
    expect(host.get('cpu_usage_iowait_total')?.linuxOnly).toBe(true);
    expect(host.get('cpu_usage_user_total')?.linuxOnly).toBeUndefined();
    for (const minutes of [1, 5, 15]) {
      const load = host.get(`system_load${minutes}`);
      expect(load?.linuxOnly).toBe(true);
      expect(load?.query).toContain(`host_cpu_load_${minutes}m_gauge`);
    }
  });
});
