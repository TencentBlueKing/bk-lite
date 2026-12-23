import { tableColumn } from '@/components/custom-table/tableColumn';
import { renderRatioProgress, renderEsLevel } from './logCellRenderers';
import { useTranslation } from '@/utils/i18n';
import { countMetric, logKpiRow, logPanel, logQuery, logTable } from './logPanel';

const ES_BASE =
  'collect_type:"elasticsearch" service.name:"bk-lite-analysis-sample"';
const ES_SERVER_BASE = `${ES_BASE} event.dataset:"elasticsearch.server"`;
const ES_SLOWLOG_BASE = `${ES_BASE} event.dataset:"elasticsearch.slowlog"`;
const ES_LEVEL = 'elasticsearch.server.level';
const ES_COMPONENT = 'elasticsearch.server.component';
const ES_NODE = 'elasticsearch.server.node.name';
const ES_SLOW_INDEX = 'elasticsearch.slowlog.index';
const ES_SLOW_TYPE = 'elasticsearch.slowlog.type';
const ES_SLOW_TOOK = 'elasticsearch.slowlog.took';
const TIME_BUCKET = '${_time}';

export const useElasticsearchDashboard = () => {
  const { t } = useTranslation();

  return {
    name: 'Elasticsearch 日志分析仪表盘',
    desc: '',
    id: 'mock-elasticsearch',
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: 'elasticsearch',
    filters: { group: true, instance: true },
    other: {},
    view_sets: [
      ...logKpiRow('elasticsearchKpiCard', 2, [
        {
          caption: { name: '总日志数', description: '当前时间范围内 Elasticsearch 日志总数' },
          color: 'primary',
          ...countMetric(ES_BASE, 'total_count')
        },
        {
          caption: { name: 'Error 日志数', description: '当前时间范围内 Error 日志总数' },
          color: 'danger',
          ...countMetric(ES_SERVER_BASE, 'error_count', `${ES_LEVEL}:"ERROR"`)
        },
        {
          caption: { name: 'Warn 日志数', description: '当前时间范围内 Warn 日志总数' },
          color: 'warning',
          ...countMetric(ES_SERVER_BASE, 'warn_count', `${ES_LEVEL}:"WARN"`)
        },
        {
          caption: { name: '慢查询/慢写入数', description: '当前时间范围内慢查询/慢写入日志总数' },
          color: 'accent',
          ...countMetric(ES_SLOWLOG_BASE, 'slow_count')
        },
        {
          caption: { name: '慢日志数', description: '当前时间范围内慢查询/慢写入日志总数' },
          color: 'info',
          ...countMetric(ES_SLOWLOG_BASE, 'slow_count')
        },
        {
          caption: { name: '活跃节点数', description: '当前时间范围内产生日志的活跃节点数' },
          color: '#2f54eb',
          metricMode: 'latest',
          value: 'node_count',
          dataSourceParams: {
            searchQuery: `${ES_SERVER_BASE} ${ES_NODE}:*`,
            query: `${ES_SERVER_BASE} ${ES_NODE}:* | stats by (_time:${TIME_BUCKET},${ES_NODE}) count() as log_count | stats by (_time) count() as node_count`
          }
        }
      ]),
      logPanel(
        { h: 3, w: 6, x: 0, y: 2 },
        { name: '日志量与高危日志趋势' },
        { chartType: 'elasticsearchTrend' },
        logQuery(
          ES_BASE,
          `stats by (_time:${TIME_BUCKET}) count() as total_count, count() if (${ES_LEVEL}:"ERROR") as error_count, count() if (${ES_LEVEL}:"WARN") as warn_count, count() if (event.dataset:"elasticsearch.slowlog") as slow_count`
        )
      ),
      logPanel(
        { h: 3, w: 6, x: 6, y: 2 },
        { name: '日志级别分布' },
        { chartType: 'elasticsearchPie', displayMaps: { key: 'elasticsearch.server.level', value: 'count' } },
        logQuery(
          `${ES_SERVER_BASE} ${ES_LEVEL}:*`,
          `stats by (${ES_LEVEL}) count() as count | sort by (count desc)`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 异常节点' },
        logTable('elasticsearchTable', [
          tableColumn('elasticsearch.server.node.name', '节点名称', { width: 160 }),
          tableColumn('error_count', 'Error (条)', { width: 110 }),
          tableColumn('warn_count', 'Warn (条)', { width: 110 }),
          tableColumn('slow_count', '慢日志 (条)', { width: 110 }),
          tableColumn('gc_count', '长 GC (次)', { width: 96 })
        ], { showIndex: true }),
        {
          queries: [
            {
              key: 'serverRows',
              query: `${ES_SERVER_BASE} ${ES_NODE}:* | stats by (${ES_NODE}) count() if (${ES_LEVEL}:"ERROR") as error_count, count() if (${ES_LEVEL}:"WARN") as warn_count | sort by (error_count desc, warn_count desc) | limit 10`
            },
            {
              key: 'slowRows',
              query: `${ES_SLOWLOG_BASE} instance_id:* | stats by (instance_id) count() as slow_count | sort by (slow_count desc) | limit 10`
            }
          ],
          transformMode: 'esNodes'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 慢日志索引' },
        logTable('elasticsearchTable', [
          tableColumn('elasticsearch.slowlog.index', '索引名称', { width: 180 }),
          tableColumn('elasticsearch.slowlog.type', '类型', { width: 90 }),
          tableColumn('slow_count', '慢日志数 (条)', { width: 110 }),
          tableColumn('p95_duration', 'P95 耗时 (ms)', { width: 120 })
        ], { showIndex: true }),
        logQuery(
          `${ES_SLOWLOG_BASE} ${ES_SLOW_INDEX}:*`,
          `extract "<p95_duration>ms" from ${ES_SLOW_TOOK} | stats by (${ES_SLOW_INDEX},${ES_SLOW_TYPE}) count() as slow_count, max(p95_duration) as p95_duration | sort by (slow_count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Top 异常组件' },
        logTable('elasticsearchTable', [
          tableColumn('elasticsearch.server.component', '组件', { width: 180 }),
          tableColumn('error_count', 'Error (条)', { width: 120 }),
          tableColumn('warn_count', 'Warn (条)', { width: 120 }),
          tableColumn('ratio', '占比', { width: 140, render: renderRatioProgress })
        ], { showIndex: true }),
        {
          searchQuery: `${ES_SERVER_BASE} ${ES_COMPONENT}:*`,
          query: `${ES_SERVER_BASE} ${ES_COMPONENT}:* | stats by (${ES_COMPONENT}) count() if (${ES_LEVEL}:"ERROR") as error_count, count() if (${ES_LEVEL}:"WARN") as warn_count | sort by (error_count desc, warn_count desc) | limit 10`,
          transformMode: 'esTopComponents'
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近慢查询/慢写入明细' },
        logTable('elasticsearchTable', [
          tableColumn('_time', '时间', { width: 160 }),
          tableColumn('instance_id', '节点', { width: 140 }),
          tableColumn('elasticsearch.slowlog.index', '索引', { width: 160 }),
          tableColumn('elasticsearch.slowlog.type', '类型', { width: 90 }),
          tableColumn('elasticsearch.slowlog.took', '耗时', { width: 96 }),
          tableColumn('elasticsearch.slowlog.source', 'source 摘要', { width: 360 })
        ]),
        { searchQuery: ES_SLOWLOG_BASE, query: `${ES_SLOWLOG_BASE} | sort by (_time desc) | limit 20` }
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近服务异常日志' },
        logTable('elasticsearchTable', [
          tableColumn('_time', '时间', { width: 160 }),
          tableColumn('elasticsearch.server.node.name', '节点', { width: 140 }),
          tableColumn('elasticsearch.server.level', '级别', { width: 90, render: renderEsLevel }),
          tableColumn('elasticsearch.server.component', '组件', { width: 120 }),
          tableColumn('elasticsearch.server.message', '消息摘要', { width: 320 })
        ]),
        logQuery(
          `${ES_SERVER_BASE} (${ES_LEVEL}:"ERROR" OR ${ES_LEVEL}:"WARN")`,
          'sort by (_time desc) | limit 20'
        )
      )
    ]
  };
};
