import { renderErrorRatio, renderLogLevel } from './logCellRenderers';
import { useTranslation } from '@/utils/i18n';
import { logPanel } from './logPanel';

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
      logPanel(
        { h: 2, w: 3, x: 0, y: 0 },
        { name: '总日志数', description: '当前时间范围内 MongoDB 日志总数' },
        {
          chartType: 'mongodbKpiCard',
          color: 'primary',
          displayMaps: { type: 'single', key: '_time', value: 'total_count' }
        },
        {
          searchQuery: MONGO_BASE,
          query: `${MONGO_BASE} | stats by (_time:${TIME_BUCKET}) count() as total_count`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 3, y: 0 },
        { name: 'Error / Fatal 日志数', description: '当前时间范围内异常日志总数' },
        {
          chartType: 'mongodbKpiCard',
          color: 'danger',
          displayMaps: { type: 'single', key: '_time', value: 'error_count' }
        },
        {
          searchQuery: `${MONGO_BASE} (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL")`,
          query:
            `${MONGO_BASE} | stats by (_time:${TIME_BUCKET}) count() if (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL") as error_count`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 6, y: 0 },
        { name: 'Warning 日志数', description: '当前时间范围内 Warning 日志总数' },
        {
          chartType: 'mongodbKpiCard',
          color: 'accent',
          displayMaps: { type: 'single', key: '_time', value: 'warning_count' }
        },
        {
          searchQuery: `${MONGO_BASE} (${MONGO_SEVERITY}:"WARN" OR ${MONGO_SEVERITY}:"WARNING")`,
          query:
            `${MONGO_BASE} | stats by (_time:${TIME_BUCKET}) count() if (${MONGO_SEVERITY}:"WARN" OR ${MONGO_SEVERITY}:"WARNING") as warning_count`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 9, y: 0 },
        { name: '涉及实例数', description: '当前时间范围内出现日志的 MongoDB 实例数' },
        {
          chartType: 'mongodbKpiCard',
          color: 'info',
          metricMode: 'latest',
          displayMaps: { type: 'single', key: '_time', value: 'instance_count' }
        },
        {
          searchQuery: `${MONGO_BASE} instance_id:*`,
          query:
            `${MONGO_BASE} instance_id:* | stats by (_time:${TIME_BUCKET},instance_id) count() as log_count | stats by (_time) count() as instance_count`
        }
      ),
      logPanel(
        { h: 3, w: 7, x: 0, y: 2 },
        { name: '日志量与高危日志趋势' },
        { chartType: 'mongodbTrend' },
        {
          searchQuery: MONGO_BASE,
          query:
            `${MONGO_BASE} | stats by (_time:${TIME_BUCKET}) count() as total_count, count() if (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL") as error_count, count() if (${MONGO_SEVERITY}:"WARN" OR ${MONGO_SEVERITY}:"WARNING") as warning_count, count() if (${MONGO_MESSAGE}:re(".*Slow.*") OR ${MONGO_MESSAGE}:re(".*slow.*")) as slow_count`
        }
      ),
      logPanel(
        { h: 3, w: 5, x: 7, y: 2 },
        { name: '日志级别分布' },
        { chartType: 'mongodbPie', displayMaps: { key: 'mongodb.log.severity', value: 'count' } },
        {
          searchQuery: `${MONGO_BASE} ${MONGO_SEVERITY}:*`,
          query: `${MONGO_BASE} ${MONGO_SEVERITY}:* | stats by (${MONGO_SEVERITY}) count() as count | sort by (count desc)`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 异常组件' },
        {
          chartType: 'mongodbTable',
          showIndex: true,
          columns: [
            { title: '组件', dataIndex: 'mongodb.log.component', key: 'mongodb.log.component', width: 160 },
            { title: 'Error / Fatal 日志数', dataIndex: 'count', key: 'count', width: 150 },
            { title: '占比', dataIndex: 'ratio', key: 'ratio', width: 140, render: renderErrorRatio }
          ]
        },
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
        {
          chartType: 'mongodbTable',
          showIndex: true,
          columns: [
            { title: '错误消息', dataIndex: 'mongodb.log.message', key: 'mongodb.log.message', width: 200 },
            { title: '出现次数', dataIndex: 'count', key: 'count', width: 110 },
            { title: '占比', dataIndex: 'ratio', key: 'ratio', width: 140, render: renderErrorRatio }
          ]
        },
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
        {
          chartType: 'mongodbTable',
          showIndex: true,
          columns: [
            { title: '上下文', dataIndex: 'mongodb.log.context', key: 'mongodb.log.context', width: 160 },
            { title: '事件数', dataIndex: 'count', key: 'count', width: 110 },
            { title: '占比', dataIndex: 'ratio', key: 'ratio', width: 140, render: renderErrorRatio }
          ]
        },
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
        {
          chartType: 'mongodbTable',
          showIndex: false,
          columns: [
            { title: '时间', dataIndex: '_time', key: '_time', width: 168 },
            { title: '实例', dataIndex: 'instance_id', key: 'instance_id', width: 160 },
            { title: '级别', dataIndex: 'mongodb.log.severity', key: 'mongodb.log.severity', width: 90, render: renderLogLevel },
            { title: '组件', dataIndex: 'mongodb.log.component', key: 'mongodb.log.component', width: 140 },
            { title: '摘要', dataIndex: 'mongodb.log.message', key: 'mongodb.log.message', width: 320 }
          ]
        },
        {
          searchQuery: `${MONGO_BASE} (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL" OR ${MONGO_SEVERITY}:"WARN" OR ${MONGO_SEVERITY}:"WARNING")`,
          query:
            `${MONGO_BASE} (${MONGO_SEVERITY}:"ERROR" OR ${MONGO_SEVERITY}:"FATAL" OR ${MONGO_SEVERITY}:"WARN" OR ${MONGO_SEVERITY}:"WARNING") | sort by (_time desc) | limit 20`
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近组件事件明细' },
        {
          chartType: 'mongodbTable',
          showIndex: false,
          columns: [
            { title: '时间', dataIndex: '_time', key: '_time', width: 168 },
            { title: '实例', dataIndex: 'instance_id', key: 'instance_id', width: 160 },
            { title: '级别', dataIndex: 'mongodb.log.severity', key: 'mongodb.log.severity', width: 90, render: renderLogLevel },
            { title: '组件', dataIndex: 'mongodb.log.component', key: 'mongodb.log.component', width: 140 },
            { title: '上下文', dataIndex: 'mongodb.log.context', key: 'mongodb.log.context', width: 140 },
            { title: '摘要', dataIndex: 'mongodb.log.message', key: 'mongodb.log.message', width: 280 }
          ]
        },
        {
          searchQuery: `${MONGO_BASE} ${MONGO_COMPONENT}:*`,
          query: `${MONGO_BASE} ${MONGO_COMPONENT}:* | sort by (_time desc) | limit 20`
        }
      )
    ]
  };
};
