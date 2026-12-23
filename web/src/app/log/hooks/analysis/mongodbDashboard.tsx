import { tableColumn } from '@/components/custom-table/tableColumn';
import { renderErrorRatio, renderLogLevel } from './logCellRenderers';
import { useTranslation } from '@/utils/i18n';
import { countMetric, logKpiRow, logPanel, logQuery, logTable } from './logPanel';

const MONGO_BASE =
  'collect_type:"mongodb" service.name:"bk-lite-analysis-sample" event.dataset:"mongodb.log"';
const MONGO_SEVERITY = 'mongodb.log.severity';
const MONGO_COMPONENT = 'mongodb.log.component';
const MONGO_CONTEXT = 'mongodb.log.context';
const MONGO_MESSAGE = 'mongodb.log.message';
const TIME_BUCKET = '${_time}';

export const useMongodbDashboard = () => {
  const { t } = useTranslation();

  return {
    name: 'MongoDB 日志分析',
    desc: '',
    id: 'mock-mongodb',
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: 'mongodb',
    filters: { group: true, instance: true },
    other: {},
    view_sets: [
      ...logKpiRow('mongodbKpiCard', 3, [
        {
          caption: { name: '总日志数', description: '当前时间范围内 MongoDB 日志总数' },
          color: 'primary',
          ...countMetric(MONGO_BASE, 'total_count')
        },
        {
          caption: { name: 'Error / Fatal 日志数', description: '当前时间范围内异常日志总数' },
          color: 'danger',
          ...countMetric(MONGO_BASE, 'error_count', {
            group: `${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL"`
          })
        },
        {
          caption: { name: 'Warning 日志数', description: '当前时间范围内 Warning 日志总数' },
          color: 'accent',
          ...countMetric(MONGO_BASE, 'warning_count', {
            group: `${MONGO_SEVERITY}:"WARN" OR ${MONGO_SEVERITY}:"WARNING"`
          })
        },
        {
          caption: { name: '涉及实例数', description: '当前时间范围内出现日志的 MongoDB 实例数' },
          color: 'info',
          metricMode: 'latest',
          value: 'instance_count',
          dataSourceParams: {
            searchQuery: `${MONGO_BASE} instance_id:*`,
            query:
              `${MONGO_BASE} instance_id:* | stats by (_time:${TIME_BUCKET},instance_id) count() as log_count | stats by (_time) count() as instance_count`
          }
        }
      ]),
      logPanel(
        { h: 3, w: 7, x: 0, y: 2 },
        { name: '日志量与高危日志趋势' },
        { chartType: 'mongodbTrend' },
        logQuery(
          MONGO_BASE,
          `stats by (_time:${TIME_BUCKET}) count() as total_count, count() if (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL") as error_count, count() if (${MONGO_SEVERITY}:"WARN" OR ${MONGO_SEVERITY}:"WARNING") as warning_count, count() if (${MONGO_MESSAGE}:re(".*Slow.*") OR ${MONGO_MESSAGE}:re(".*slow.*")) as slow_count`
        )
      ),
      logPanel(
        { h: 3, w: 5, x: 7, y: 2 },
        { name: '日志级别分布' },
        { chartType: 'mongodbPie', displayMaps: { key: 'mongodb.log.severity', value: 'count' } },
        logQuery(
          `${MONGO_BASE} ${MONGO_SEVERITY}:*`,
          `stats by (${MONGO_SEVERITY}) count() as count | sort by (count desc)`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 异常组件' },
        logTable('mongodbTable', [
          tableColumn('mongodb.log.component', '组件', { width: 160 }),
          tableColumn('count', 'Error / Fatal 日志数', { width: 150 }),
          tableColumn('ratio', '占比', { width: 140, render: renderErrorRatio })
        ], { showIndex: true }),
        {
          searchQuery: `${MONGO_BASE} (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL") ${MONGO_COMPONENT}:*`,
          query:
            `${MONGO_BASE} (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL") ${MONGO_COMPONENT}:* | stats by (${MONGO_COMPONENT}) count() as count | sort by (count desc) | limit 5`,
          transformMode: 'mongoTopComponents'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 错误消息' },
        logTable('mongodbTable', [
          tableColumn('mongodb.log.message', '错误消息', { width: 200 }),
          tableColumn('count', '出现次数', { width: 110 }),
          tableColumn('ratio', '占比', { width: 140, render: renderErrorRatio })
        ], { showIndex: true }),
        {
          searchQuery: `${MONGO_BASE} (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL") ${MONGO_MESSAGE}:*`,
          query:
            `${MONGO_BASE} (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL") ${MONGO_MESSAGE}:* | stats by (${MONGO_MESSAGE}) count() as count | sort by (count desc) | limit 5`,
          transformMode: 'mongoTopMessages'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Top 上下文' },
        logTable('mongodbTable', [
          tableColumn('mongodb.log.context', '上下文', { width: 160 }),
          tableColumn('count', '事件数', { width: 110 }),
          tableColumn('ratio', '占比', { width: 140, render: renderErrorRatio })
        ], { showIndex: true }),
        {
          searchQuery: `${MONGO_BASE} ${MONGO_CONTEXT}:*`,
          query:
            `${MONGO_BASE} ${MONGO_CONTEXT}:* | stats by (${MONGO_CONTEXT}) count() as count | sort by (count desc) | limit 5`,
          transformMode: 'mongoTopContexts'
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近错误/告警事件' },
        logTable('mongodbTable', [
          tableColumn('_time', '时间', { width: 168 }),
          tableColumn('instance_id', '实例', { width: 160 }),
          tableColumn('mongodb.log.severity', '级别', { width: 90, render: renderLogLevel }),
          tableColumn('mongodb.log.component', '组件', { width: 140 }),
          tableColumn('mongodb.log.message', '摘要', { width: 320 })
        ]),
        logQuery(
          `${MONGO_BASE} (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL" OR ${MONGO_SEVERITY}:"WARN" OR ${MONGO_SEVERITY}:"WARNING")`,
          'sort by (_time desc) | limit 20'
        )
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近组件事件明细' },
        logTable('mongodbTable', [
          tableColumn('_time', '时间', { width: 168 }),
          tableColumn('instance_id', '实例', { width: 160 }),
          tableColumn('mongodb.log.severity', '级别', { width: 90, render: renderLogLevel }),
          tableColumn('mongodb.log.component', '组件', { width: 140 }),
          tableColumn('mongodb.log.context', '上下文', { width: 140 }),
          tableColumn('mongodb.log.message', '摘要', { width: 280 })
        ]),
        logQuery(`${MONGO_BASE} ${MONGO_COMPONENT}:*`, 'sort by (_time desc) | limit 20')
      )
    ]
  };
};
