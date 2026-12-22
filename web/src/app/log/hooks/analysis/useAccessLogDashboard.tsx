import { useTranslation } from '@/utils/i18n';
import { logPanel } from './logPanel';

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
      logPanel(
        { h: 2, w: 3, x: 0, y: 0 },
        { name: '总请求数', description: `当前时间范围内 ${label} 请求总数` },
        {
          chartType: `${type}KpiCard`,
          color: 'primary',
          displayMaps: { type: 'single', key: '_time', value: 'total_count' }
        },
        {
          searchQuery: access,
          query: `${access} | stats by (_time:${timeBucket}) count() as total_count`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 3, y: 0 },
        { name: '4xx 请求数', description: '当前时间范围内 4xx 请求总数' },
        {
          chartType: `${type}KpiCard`,
          color: 'warning',
          displayMaps: { type: 'single', key: '_time', value: 'error4xx' }
        },
        {
          searchQuery: `${access} ${clientError}`,
          query: `${access} | stats by (_time:${timeBucket}) count() if (${clientError}) as error4xx`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 6, y: 0 },
        { name: '5xx 请求数', description: '当前时间范围内 5xx 请求总数' },
        {
          chartType: `${type}KpiCard`,
          color: 'danger',
          displayMaps: { type: 'single', key: '_time', value: 'error5xx' }
        },
        {
          searchQuery: `${access} ${serverError}`,
          query: `${access} | stats by (_time:${timeBucket}) count() if (${serverError}) as error5xx`
        }
      ),
      logPanel(
        { h: 2, w: 3, x: 9, y: 0 },
        { name: '响应字节总量', description: '当前时间范围内响应流量总量' },
        {
          chartType: `${type}KpiCard`,
          color: 'info',
          displayMaps: { type: 'single', key: '_time', value: 'traffic_bytes' },
          valueFormatter: (value: number) => {
            if (!Number.isFinite(value)) return '--';
            if (value >= 1024 * 1024 * 1024) {
              return `${(value / 1024 / 1024 / 1024).toFixed(2)}GB`;
            }
            return `${(value / 1024 / 1024).toFixed(0)}MB`;
          }
        },
        {
          searchQuery: access,
          query: `${access} | math ${bytes} as response_bytes | stats by (_time:${timeBucket}) sum(response_bytes) as traffic_bytes`
        }
      ),
      logPanel(
        { h: 3, w: 7, x: 0, y: 2 },
        { name: '请求量与异常趋势' },
        { chartType: `${type}Trend` },
        {
          searchQuery: access,
          query:
            `${access} | stats by (_time:${timeBucket}) count() as total_count, count() if (${clientError}) as error4xx, count() if (${serverError}) as error5xx`
        }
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
        {
          searchQuery: `${access} ${errorStatus} ${url}:*`,
          query:
            `${access} ${errorStatus} ${url}:* | stats by (${url}) count() as count | sort by (count desc) | limit 10`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: sourceTitle },
        {
          chartType: 'dockerBar',
          barColor: '#13c2c2',
          displayMaps: { key: sourceField, value: 'count' }
        },
        {
          searchQuery: `${access} ${errorStatus} ${sourceField}:*`,
          query:
            `${access} ${errorStatus} ${sourceField}:* | stats by (${sourceField}) count() as count | sort by (count desc) | limit 10`
        }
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
        {
          chartType: `${type}Table`,
          showIndex: false,
          columns: [
            { title: '时间', dataIndex: '_time', key: '_time', width: 160 },
            { title: '状态码', dataIndex: status, key: status, width: 90, render: renderStatusTag },
            { title: '方法', dataIndex: `${type}.access.method`, key: `${type}.access.method`, width: 86 },
            { title: 'URL', dataIndex: url, key: url, width: 220 },
            { title: '客户端 IP', dataIndex: `${type}.access.remote_ip`, key: `${type}.access.remote_ip`, width: 128 }
          ]
        },
        {
          searchQuery: `${access} ${serverError}`,
          query: `${access} ${serverError} | sort by (_time desc) | limit 20`
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近错误日志' },
        {
          chartType: `${type}Table`,
          showIndex: false,
          columns: [
            { title: '时间', dataIndex: '_time', key: '_time', width: 160 },
            { title: '级别', dataIndex: level, key: level, width: 90, render: renderWebLevel },
            { title: errorColumn.title, dataIndex: errorColumn.dataIndex, key: errorColumn.dataIndex, width: errorColumn.width },
            { title: '消息摘要', dataIndex: `${type}.error.message`, key: `${type}.error.message`, width: 360 }
          ]
        },
        {
          searchQuery: `${errors} ${level}:*`,
          query: `${errors} ${level}:* | sort by (_time desc) | limit 20`
        }
      )
    ]
  };
}
