import { describe, expect, it } from 'vitest';
import { DASHBOARD_METRICS as mysql } from '../../mysql/config';
import { POSTGRESQL_DASHBOARD_CONFIG as postgres } from '../../postgresql/config';
import { RABBITMQ_DASHBOARD_CONFIG as rabbitmq } from '../../rabbitmq/config';
import { ZOOKEEPER_DASHBOARD_CONFIG as zookeeper } from '../../zookeeper/config';

describe('看板指标与采集字段', () => {
  it('直接采样和速率都保留实例约束，速率使用看板选择的窗口', () => {
    expect(mysql.find((item) => item.name === 'mysql_uptime')).toMatchObject({
      display_name: 'MySQL 运行时长',
      query: 'mysql_uptime{__$labels__}',
      unit: 's'
    });
    expect(mysql.find((item) => item.name === 'mysql_threads_created_rate')).toMatchObject({
      query: 'rate(mysql_threads_created{__$labels__}[__$window__])',
      unit: 'cps'
    });
  });

  it('PostgreSQL 先按时间窗口计算速率，再汇总各数据库', () => {
    const commits = postgres.metrics.find((item) => item.name === 'postgresql_xact_commit_rate');
    expect(commits?.query).toBe('sum without (db) (rate(postgresql_xact_commit{__$labels__}[__$window__]))');
  });

  it('RabbitMQ 队列查询和展示均保留队列与 vhost 维度', () => {
    const queues = rabbitmq.metrics.filter((item) => item.name.startsWith('rabbitmq_queue_'));
    expect(queues).toHaveLength(4);
    for (const metric of queues) {
      expect(metric.query).toBe(`sum by (queue, vhost) (${metric.name}{__$labels__})`);
      expect(metric.dimensions?.map((item) => item.name)).toEqual(['queue', 'vhost']);
    }
  });

  it('环比保留指标的优劣方向和次要字段的显示顺序', () => {
    const memory = rabbitmq.summaryCards.find(item => item.metric === 'rabbitmq_node_mem_used_pct');
    expect(memory).toMatchObject({ compare: true, compareFavorableDirection: 'down', icon: 'memory' });
    expect(memory?.footer?.map(item => item.label)).toEqual(['已用', '上限']);
    expect(memory?.guide[0].label).toBe(memory?.title);
  });

  it('同名规则不覆盖独立命名的采集字段', () => {
    const fsync = zookeeper.metrics.find((item) => item.name === 'zookeeper_fsync_threshold_exceed_rate');
    expect(fsync?.query).toBe('rate(zookeeper_fsync_threshold_exceed_count{__$labels__}[__$window__])');
  });
});
