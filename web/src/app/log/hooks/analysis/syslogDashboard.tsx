import { tableColumn } from '@/components/custom-table/tableColumn';
import { renderRatioProgress } from './logCellRenderers';
import { useTranslation } from '@/utils/i18n';
import { countMetric, logKpiRow, logPanel, logQuery, logTable } from './logPanel';

const SYSLOG_BASE = 'collect_type:"syslog"';
const SYSLOG_HOST = 'hostname';
const SYSLOG_APP = 'appname';
const SYSLOG_FACILITY = 'facility';
const SYSLOG_SEVERITY = 'severity';
const TIME_BUCKET = '${_time}';
const SYSLOG_HIGH_FILTER =
  'severity:"critical" OR severity:"error" OR severity:"alert" OR severity:"emergency" OR severity:"crit" OR severity:"err"';

const SYSLOG_SEVERITY_META: Record<string, { label: string; text: string; background: string }> = {
  emergency: { label: 'Emergency', text: '#cf1322', background: 'rgba(207, 19, 34, 0.12)' },
  alert: { label: 'Alert', text: '#f5222d', background: 'rgba(245, 34, 45, 0.12)' },
  critical: { label: 'Critical', text: '#fa541c', background: 'rgba(250, 84, 28, 0.12)' },
  crit: { label: 'Critical', text: '#fa541c', background: 'rgba(250, 84, 28, 0.12)' },
  error: { label: 'Error', text: '#ff4d4f', background: 'rgba(255, 77, 79, 0.12)' },
  err: { label: 'Error', text: '#ff4d4f', background: 'rgba(255, 77, 79, 0.12)' },
  warning: { label: 'Warning', text: '#faad14', background: 'rgba(250, 173, 20, 0.14)' },
  warn: { label: 'Warning', text: '#faad14', background: 'rgba(250, 173, 20, 0.14)' },
  notice: { label: 'Notice', text: '#13c2c2', background: 'rgba(19, 194, 194, 0.12)' },
  info: { label: 'Info', text: '#1677ff', background: 'rgba(22, 119, 255, 0.12)' },
  debug: { label: 'Debug', text: '#8c8c8c', background: 'rgba(140, 140, 140, 0.12)' }
};

const renderSyslogSeverity = (value: unknown) => {
  const key = String(value || '').trim().toLowerCase();
  const meta = SYSLOG_SEVERITY_META[key] || {
    label: String(value || '--'),
    text: '#5a6d7f',
    background: 'rgba(90, 109, 127, 0.12)'
  };

  return (
    <span
      className="inline-flex items-center rounded px-2 py-0.5 text-xs font-medium"
      style={{ color: meta.text, backgroundColor: meta.background }}
    >
      {meta.label}
    </span>
  );
};

export const useSyslogDashboard = () => {
  const { t } = useTranslation();

  return {
    name: 'Syslog 日志分析仪表盘',
    desc: '',
    id: 'mock-syslog',
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: 'syslog',
    filters: { group: true, instance: false },
    other: {},
    view_sets: [
      ...logKpiRow('syslogKpiCard', 3, [
        {
          caption: { name: '总日志数', description: '当前时间范围内 Syslog 日志总数' },
          color: 'primary',
          ...countMetric(SYSLOG_BASE, 'total_count')
        },
        {
          caption: { name: '高危日志数', description: '当前时间范围内高严重级别日志总数' },
          color: 'danger',
          ...countMetric(SYSLOG_BASE, 'high_count', { group: SYSLOG_HIGH_FILTER })
        },
        {
          caption: { name: '活跃主机数', description: '在该时间范围内产生日志的主机数量' },
          color: 'accent',
          metricMode: 'latest',
          value: 'active_host_count',
          dataSourceParams: {
            searchQuery: `${SYSLOG_BASE} ${SYSLOG_HOST}:*`,
            query: `${SYSLOG_BASE} ${SYSLOG_HOST}:* | stats by (_time:${TIME_BUCKET},${SYSLOG_HOST}) count() as host_count | stats by (_time) count() as active_host_count`
          }
        },
        {
          caption: { name: '活跃应用数', description: '在该时间范围内产生日志的应用数量' },
          color: 'info',
          metricMode: 'latest',
          value: 'active_app_count',
          dataSourceParams: {
            searchQuery: `${SYSLOG_BASE} ${SYSLOG_APP}:*`,
            query: `${SYSLOG_BASE} ${SYSLOG_APP}:* | stats by (_time:${TIME_BUCKET},${SYSLOG_APP}) count() as app_count | stats by (_time) count() as active_app_count`
          }
        }
      ]),
      logPanel(
        { h: 3, w: 7, x: 0, y: 2 },
        { name: '日志量与高危日志趋势' },
        { chartType: 'syslogTrend' },
        logQuery(
          SYSLOG_BASE,
          `stats by (_time:${TIME_BUCKET}) count() as total_count, count() if (${SYSLOG_HIGH_FILTER}) as high_count`
        )
      ),
      logPanel(
        { h: 3, w: 5, x: 7, y: 2 },
        { name: '严重级别分布' },
        { chartType: 'syslogPie', displayMaps: { key: 'severity', value: 'count' } },
        logQuery(
          `${SYSLOG_BASE} ${SYSLOG_SEVERITY}:*`,
          `stats by (${SYSLOG_SEVERITY}) count() as count | sort by (count desc)`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 高危主机' },
        logTable('syslogTable', [
          tableColumn('hostname', '主机', { width: 150 }),
          tableColumn('total_count', '总日志数 (条)', { width: 110 }),
          tableColumn('high_count', '高危日志数 (条)', { width: 120 }),
          tableColumn('ratio', '高危占比', { width: 140, render: renderRatioProgress })
        ], { showIndex: true }),
        {
          searchQuery: `${SYSLOG_BASE} ${SYSLOG_HOST}:*`,
          query: `${SYSLOG_BASE} ${SYSLOG_HOST}:* | stats by (${SYSLOG_HOST}) count() as total_count, count() if (${SYSLOG_HIGH_FILTER}) as high_count | sort by (high_count desc, total_count desc) | limit 10`,
          transformMode: 'highRiskRatio'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 高危应用' },
        logTable('syslogTable', [
          tableColumn('appname', '应用', { width: 150 }),
          tableColumn('total_count', '总日志数 (条)', { width: 110 }),
          tableColumn('high_count', '高危日志数 (条)', { width: 120 }),
          tableColumn('ratio', '高危占比', { width: 140, render: renderRatioProgress })
        ], { showIndex: true }),
        {
          searchQuery: `${SYSLOG_BASE} ${SYSLOG_APP}:*`,
          query: `${SYSLOG_BASE} ${SYSLOG_APP}:* | stats by (${SYSLOG_APP}) count() as total_count, count() if (${SYSLOG_HIGH_FILTER}) as high_count | sort by (high_count desc, total_count desc) | limit 10`,
          transformMode: 'highRiskRatio'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Facility 分布' },
        { chartType: 'dockerBar', barColor: '#1677ff', displayMaps: { key: 'facility', value: 'count' } },
        logQuery(
          `${SYSLOG_BASE} ${SYSLOG_FACILITY}:*`,
          `stats by (${SYSLOG_FACILITY}) count() as count | sort by (count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近高危日志' },
        logTable('syslogTable', [
          tableColumn('_time', '时间', { width: 160 }),
          tableColumn('hostname', '主机', { width: 140 }),
          tableColumn('appname', '应用', { width: 120 }),
          tableColumn('facility', 'Facility', { width: 90 }),
          tableColumn('severity', 'Severity', { width: 96, render: renderSyslogSeverity }),
          tableColumn('procid', '进程ID', { width: 90 }),
          tableColumn('source_ip', '来源IP', { width: 110 }),
          tableColumn('message', '消息摘要', { width: 320 })
        ]),
        logQuery(`${SYSLOG_BASE} (${SYSLOG_HIGH_FILTER})`, 'sort by (_time desc) | limit 20')
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近 Syslog 明细' },
        logTable('syslogTable', [
          tableColumn('_time', '时间', { width: 160 }),
          tableColumn('hostname', '主机', { width: 140 }),
          tableColumn('appname', '应用', { width: 120 }),
          tableColumn('facility', 'Facility', { width: 90 }),
          tableColumn('severity', 'Severity', { width: 96, render: renderSyslogSeverity }),
          tableColumn('procid', '进程ID', { width: 90 }),
          tableColumn('source_ip', '来源IP', { width: 110 }),
          tableColumn('message', '消息摘要', { width: 320 })
        ]),
        { searchQuery: SYSLOG_BASE, query: `${SYSLOG_BASE} | sort by (_time desc) | limit 20` }
      )
    ]
  };
};
