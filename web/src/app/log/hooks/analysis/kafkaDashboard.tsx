import { tableColumn } from '@/components/custom-table/tableColumn';
import { renderLogLevel } from './logCellRenderers';
import { useTranslation } from '@/utils/i18n';
import { countMetric, logKpiRow, logPanel, logQuery, logTable } from './logPanel';

const KAFKA_BASE =
  'collect_type:"kafka" service.name:"bk-lite-analysis-sample" event.dataset:"kafka.log"';
const KAFKA_LEVEL = 'kafka.log.level';
const KAFKA_COMPONENT = 'kafka.log.component';
const KAFKA_MESSAGE = 'kafka.log.message';
const KAFKA_TRACE_CLASS = 'kafka.log.trace.class';
const TIME_BUCKET = '${_time}';

export const useKafkaDashboard = () => {
  const { t } = useTranslation();

  return {
    name: 'Kafka 日志分析',
    desc: '',
    id: 'mock-kafka',
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: 'kafka',
    filters: { group: true, instance: true },
    other: {},
    view_sets: [
      ...logKpiRow('kafkaKpiCard', 3, [
        {
          caption: { name: '总日志数', description: '当前时间范围内 Kafka 日志总数' },
          color: 'primary',
          ...countMetric(KAFKA_BASE, 'total_count')
        },
        {
          caption: { name: 'Error / Fatal 日志数', description: '当前时间范围内异常日志总数' },
          color: 'danger',
          ...countMetric(KAFKA_BASE, 'error_count', { group: `${KAFKA_LEVEL}:"ERROR" OR ${KAFKA_LEVEL}:"FATAL"` })
        },
        {
          caption: { name: 'Warning 日志数', description: '当前时间范围内 warning 日志总数' },
          color: 'warning',
          ...countMetric(KAFKA_BASE, 'warning_count', {
            group: `${KAFKA_LEVEL}:"WARN" OR ${KAFKA_LEVEL}:"WARNING"`
          })
        },
        {
          caption: { name: '异常堆栈日志数', description: '当前时间范围内异常堆栈日志总数' },
          color: 'accent',
          ...countMetric(KAFKA_BASE, 'stack_count', `${KAFKA_TRACE_CLASS}:*`)
        }
      ]),
      logPanel(
        { h: 3, w: 7, x: 0, y: 2 },
        { name: '日志量与高危日志趋势' },
        { chartType: 'kafkaTrend' },
        logQuery(
          KAFKA_BASE,
          `stats by (_time:${TIME_BUCKET}) count() as total_count, count() if (${KAFKA_LEVEL}:"ERROR" OR ${KAFKA_LEVEL}:"FATAL") as error_count, count() if (${KAFKA_LEVEL}:"WARN" OR ${KAFKA_LEVEL}:"WARNING") as warning_count, count() if (${KAFKA_TRACE_CLASS}:*) as stack_count`
        )
      ),
      logPanel(
        { h: 3, w: 5, x: 7, y: 2 },
        { name: '日志级别分布' },
        { chartType: 'kafkaPie', displayMaps: { key: 'kafka.log.level', value: 'count' } },
        logQuery(
          `${KAFKA_BASE} ${KAFKA_LEVEL}:*`,
          `stats by (${KAFKA_LEVEL}) count() as count | sort by (count desc)`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 异常类' },
        {
          chartType: 'kafkaBar',
          direction: 'horizontal',
          displayMaps: { key: 'kafka.log.trace.class', value: 'count' }
        },
        logQuery(
          `${KAFKA_BASE} ${KAFKA_TRACE_CLASS}:*`,
          `stats by (${KAFKA_TRACE_CLASS}) count() as count | sort by (count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 异常组件' },
        logTable('kafkaTable', [
          tableColumn('kafka.log.component', '组件', { width: 180 }),
          tableColumn('error_count', 'Error / Fatal', { width: 120 }),
          tableColumn('warning_count', 'Warning', { width: 120 }),
          tableColumn('stack_count', '异常堆栈', { width: 120 })
        ], { showIndex: true }),
        logQuery(
          `${KAFKA_BASE} ${KAFKA_COMPONENT}:*`,
          `stats by (${KAFKA_COMPONENT}) count() if (${KAFKA_LEVEL}:"ERROR" OR ${KAFKA_LEVEL}:"FATAL") as error_count, count() if (${KAFKA_LEVEL}:"WARN" OR ${KAFKA_LEVEL}:"WARNING") as warning_count, count() if (${KAFKA_TRACE_CLASS}:*) as stack_count | sort by (error_count desc, warning_count desc, stack_count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Top 高频错误消息' },
        logTable('kafkaTable', [
          tableColumn('kafka.log.message', '错误消息', { width: 340 }),
          tableColumn('count', '出现次数', { width: 110 })
        ], { showIndex: true }),
        logQuery(
          `${KAFKA_BASE} (${KAFKA_LEVEL}:"ERROR" OR ${KAFKA_LEVEL}:"FATAL" OR ${KAFKA_LEVEL}:"WARN" OR ${KAFKA_LEVEL}:"WARNING") ${KAFKA_MESSAGE}:*`,
          `stats by (${KAFKA_MESSAGE}) count() as count | sort by (count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近异常堆栈明细' },
        logTable('kafkaTable', [
          tableColumn('_time', '时间', { width: 180 }),
          tableColumn('instance_id', '实例 / Broker', { width: 170 }),
          tableColumn('kafka.log.level', '级别', { width: 90, render: renderLogLevel }),
          tableColumn('kafka.log.component', '组件', { width: 140 }),
          tableColumn('kafka.log.trace.class', '异常类型', { width: 220 }),
          tableColumn('kafka.log.trace.message', '消息摘要', { width: 320 })
        ]),
        logQuery(`${KAFKA_BASE} ${KAFKA_TRACE_CLASS}:*`, 'sort by (_time desc) | limit 20')
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近 Error/Warn 日志' },
        logTable('kafkaTable', [
          tableColumn('_time', '时间', { width: 180 }),
          tableColumn('instance_id', '实例 / Broker', { width: 170 }),
          tableColumn('kafka.log.level', '级别', { width: 90, render: renderLogLevel }),
          tableColumn('kafka.log.component', '组件', { width: 140 }),
          tableColumn('kafka.log.message', '消息摘要', { width: 340 })
        ]),
        logQuery(
          `${KAFKA_BASE} (${KAFKA_LEVEL}:"ERROR" OR ${KAFKA_LEVEL}:"FATAL" OR ${KAFKA_LEVEL}:"WARN" OR ${KAFKA_LEVEL}:"WARNING")`,
          'sort by (_time desc) | limit 20'
        )
      )
    ]
  };
};
