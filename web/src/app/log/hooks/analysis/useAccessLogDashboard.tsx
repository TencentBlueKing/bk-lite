import { tableColumn } from '@/components/custom-table/tableColumn';
import { useTranslation } from '@/utils/i18n';
import { countMetric, logKpiRow, logPanel, logQuery, logTable } from './logPanel';

const WEB_LEVEL_META: Record<
  string,
  { label: string; text: string; background: string }
> = {
  error: { label: 'Error', text: '#f5222d', background: 'rgba(245, 34, 45, 0.12)' },
  warn: { label: 'Warn', text: '#fa8c16', background: 'rgba(250, 140, 22, 0.12)' },
  warning: { label: 'Warn', text: '#fa8c16', background: 'rgba(250, 140, 22, 0.12)' },
  notice: { label: 'Notice', text: '#1677ff', background: 'rgba(22, 119, 255, 0.12)' }
};

const renderWebLevel = (value: unknown) => {
  const key = String(value || '').trim().toLowerCase();
  const meta = WEB_LEVEL_META[key] || {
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

const renderStatusTag = (value: unknown) => {
  const status = Number(value || 0);
  const colors =
    status >= 500
      ? { text: '#f5222d', background: 'rgba(245, 34, 45, 0.12)' }
      : status >= 400
        ? { text: '#fa8c16', background: 'rgba(250, 140, 22, 0.12)' }
        : { text: '#1677ff', background: 'rgba(22, 119, 255, 0.12)' };

  return (
    <span
      className="inline-flex min-w-[44px] items-center justify-center rounded px-2 py-0.5 text-xs font-medium"
      style={{ color: colors.text, backgroundColor: colors.background }}
    >
      {status || '--'}
    </span>
  );
};

interface AccessLogOptions {
  type: 'apache' | 'nginx';
  label: string;
  sourceField: string;
  sourceTitle: string;
  errorColumn: { title: string; dataIndex: string; width: number };
}

export function useAccessLogDashboard({ type, label, sourceField, sourceTitle, errorColumn }: AccessLogOptions) {
  const base =
    `collect_type:"${type}" service.name:"bk-lite-analysis-sample"`;
  const access = `${base} event.dataset:"${type}.access"`;
  const errors = `${base} event.dataset:"${type}.error"`;
  const status = `${type}.access.response_code`;
  const url = `${type}.access.url`;
  const bytes = `${type}.access.body_sent.bytes`;
  const level = `${type}.error.level`;
  const timeBucket = '${_time}';
  const clientError = `${status}:re("4..")`;
  const serverError = `${status}:re("5..")`;
  const errorStatus = `(${clientError} OR ${serverError})`;
  const { t } = useTranslation();
  const statusCounts = () => ({
    searchQuery: `${access} ${status}:*`,
    queries: [
      { key: '2xx', query: `${access} ${status}:"2*" | stats count() as count` },
      { key: '4xx', query: `${access} ${clientError} | stats count() as count` },
      { key: '5xx', query: `${access} ${serverError} | stats count() as count` }
    ],
    transformMode: 'statusGroupCounts'
  });

  return {
    name: `${label} 日志分析`,
    desc: '',
    id: `mock-${type}`,
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: type,
    filters: { group: true, instance: true },
    other: {},
    view_sets: [
      ...logKpiRow(`${type}KpiCard`, 3, [
        {
          caption: { name: '总请求数', description: `当前时间范围内 ${label} 请求总数` },
          color: 'primary',
          ...countMetric(access, 'total_count')
        },
        {
          caption: { name: '4xx 请求数', description: '当前时间范围内 4xx 请求总数' },
          color: 'warning',
          ...countMetric(access, 'error4xx', clientError)
        },
        {
          caption: { name: '5xx 请求数', description: '当前时间范围内 5xx 请求总数' },
          color: 'danger',
          ...countMetric(access, 'error5xx', serverError)
        },
        {
          caption: { name: '响应字节总量', description: '当前时间范围内响应流量总量' },
          color: 'info',
          valueFormatter: (value: number) => {
            if (!Number.isFinite(value)) return '--';
            if (value >= 1024 * 1024 * 1024) {
              return `${(value / 1024 / 1024 / 1024).toFixed(2)}GB`;
            }
            return `${(value / 1024 / 1024).toFixed(0)}MB`;
          },
          value: 'traffic_bytes',
          dataSourceParams: {
            searchQuery: access,
            query: `${access} | math ${bytes} as response_bytes | stats by (_time:${timeBucket}) sum(response_bytes) as traffic_bytes`
          }
        }
      ]),
      logPanel(
        { h: 3, w: 7, x: 0, y: 2 },
        { name: '请求量与异常趋势' },
        { chartType: `${type}Trend` },
        logQuery(
          access,
          `stats by (_time:${timeBucket}) count() as total_count, count() if (${clientError}) as error4xx, count() if (${serverError}) as error5xx`
        )
      ),
      logPanel(
        { h: 3, w: 5, x: 7, y: 2 },
        { name: '状态码类别分布' },
        { chartType: `${type}Pie`, displayMaps: { key: 'status_group', value: 'count' } },
        statusCounts()
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 错误 URL' },
        {
          chartType: 'dockerBar',
          barColor: '#1677ff',
          displayMaps: { key: url, value: 'count' }
        },
        logQuery(
          `${access} ${errorStatus} ${url}:*`,
          `stats by (${url}) count() as count | sort by (count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: sourceTitle },
        {
          chartType: 'dockerBar',
          barColor: '#13c2c2',
          displayMaps: { key: sourceField, value: 'count' }
        },
        logQuery(
          `${access} ${errorStatus} ${sourceField}:*`,
          `stats by (${sourceField}) count() as count | sort by (count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: '状态码类别排行' },
        { chartType: 'dockerBar', barColor: '#722ed1', displayMaps: { key: 'status_group', value: 'count' } },
        statusCounts()
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近 5xx 请求' },
        logTable(`${type}Table`, [
          tableColumn('_time', '时间', { width: 160 }),
          tableColumn(status, '状态码', { width: 90, render: renderStatusTag }),
          tableColumn(`${type}.access.method`, '方法', { width: 86 }),
          tableColumn(url, 'URL', { width: 220 }),
          tableColumn(`${type}.access.remote_ip`, '客户端 IP', { width: 128 })
        ]),
        logQuery(`${access} ${serverError}`, 'sort by (_time desc) | limit 20')
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近错误日志' },
        logTable(`${type}Table`, [
          tableColumn('_time', '时间', { width: 160 }),
          tableColumn(level, '级别', { width: 90, render: renderWebLevel }),
          tableColumn(errorColumn.dataIndex, errorColumn.title, { width: errorColumn.width }),
          tableColumn(`${type}.error.message`, '消息摘要', { width: 360 })
        ]),
        logQuery(`${errors} ${level}:*`, 'sort by (_time desc) | limit 20')
      )
    ]
  };
}
