import { describe, expect, it } from 'vitest';

import { ACTIVEMQ_DASHBOARD_CONFIG as broker } from '../../activemq/config';
import { HOST_DASHBOARD_CONFIG as host } from '../../host/config';
import { INFLUXDB_DASHBOARD_CONFIG as database } from '../../influxdb/config';

describe('dashboard identity and trend guides', () => {
  it('scopes collection status to the correct instance and collector', () => {
    expect(broker).toMatchObject({
      routeKey: 'activemq',
      pageTitle: 'ActiveMQ 监控仪表盘',
      objectFallbackName: 'ActiveMQ',
      instanceType: 'activemq',
      collectionStatusQuery: "count({instance_type='activemq', collect_type='middleware', __$labels__}) by (instance_id)",
      metaItems: ['Telegraf', 'middleware', 'Topic']
    });
    expect(host.routeKey).toBe('host');
    expect(host.collectionStatusQuery).toBe("count({instance_type='os', __$labels__}) by (instance_id)");
  });

  it('keeps a shared explanation distinct from the first series label', () => {
    const throughput = broker.charts[0];
    expect(throughput.metric).toBe('activemq_topics_enqueue_rate');
    expect(throughput.guide.map(item => item.label)).toEqual(['消息吞吐']);
    expect(throughput.series.map(item => item.label)).toEqual(['入队速率', '出队速率']);
  });

  it('pairs per-series explanations with the displayed aliases in order', () => {
    const requests = database.charts[0];
    expect(requests.guide).toEqual([
      { label: '写入', detail: 'HTTP 写入请求速率。' },
      { label: '查询', detail: 'HTTP 查询请求速率。' }
    ]);
    expect(requests.series.map(item => item.label)).toEqual(['写入', '查询']);
  });
});
