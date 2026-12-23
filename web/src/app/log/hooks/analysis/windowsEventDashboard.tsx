import { tableColumn } from '@/components/custom-table/tableColumn';
import { useTranslation } from '@/utils/i18n';
import { countMetric, logKpiRow, logPanel, logQuery, logTable } from './logPanel';

import { WINDOWS_EVENT_BASE_QUERY as WIN_BASE } from './windowsEventLogQueries';
const WIN_EVENT_ID = 'winlog.event_id';
const WIN_CHANNEL = 'winlog.channel';
const WIN_PROVIDER = 'winlog.provider_name';
const WIN_HOST = 'winlog.computer_name';
const WIN_LEVEL = 'log.level';
const TIME_BUCKET = '${_time}';
const SECURITY_EVENT_FILTER =
  'winlog.event_id:"4624" OR winlog.event_id:"4625" OR winlog.event_id:"1102"';
const ABNORMAL_EVENT_FILTER =
  'winlog.event_id:"4625" OR winlog.event_id:"7031" OR winlog.event_id:"1000" OR winlog.event_id:"1102"';

const renderTag = (
  label: unknown,
  textColor: string,
  backgroundColor: string,
  minWidth?: number
) => (
  <span
    className="inline-flex items-center justify-center rounded px-2 py-0.5 text-xs font-medium"
    style={{ color: textColor, backgroundColor, minWidth }}
  >
    {String(label || '--')}
  </span>
);

const renderEventLevel = (value: unknown) => {
  const raw = String(value || '').trim().toLowerCase();
  const text =
    raw === 'error' ? '错误' : raw === 'warning' ? '警告' : raw === 'information' ? '信息' : raw || '--';
  const colorMap: Record<string, { text: string; background: string }> = {
    错误: { text: '#f5222d', background: 'rgba(245, 34, 45, 0.12)' },
    警告: { text: '#fa8c16', background: 'rgba(250, 140, 22, 0.12)' },
    信息: { text: '#1677ff', background: 'rgba(22, 119, 255, 0.12)' }
  };
  const meta = colorMap[text] || {
    text: '#5a6d7f',
    background: 'rgba(90, 109, 127, 0.12)'
  };

  return renderTag(text || '--', meta.text, meta.background, 52);
};

export const useWindowsEventDashboard = () => {
  const { t } = useTranslation();

  return {
    name: 'Windows 事件日志分析',
    desc: '',
    id: 'mock-winlogbeat',
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: 'winlogbeat',
    filters: { group: true, instance: true },
    other: {},
    view_sets: [
      ...logKpiRow('windowsEventKpiCard', 3, [
        {
          caption: { name: '总事件数', description: '所有通道事件总数' },
          color: 'primary',
          ...countMetric(WIN_BASE, 'total_count')
        },
        {
          caption: { name: '关键安全事件数', description: '按固定事件 ID 集合统计的关键安全事件数' },
          color: 'danger',
          ...countMetric(WIN_BASE, 'high_risk_count', { group: SECURITY_EVENT_FILTER })
        },
        {
          caption: { name: '登录失败数', description: '事件 ID 4625 统计' },
          color: 'accent',
          ...countMetric(WIN_BASE, 'login_fail', `${WIN_EVENT_ID}:"4625"`)
        },
        {
          caption: { name: '活跃主机数', description: '产生事件的主机数量' },
          color: 'info',
          metricMode: 'latest',
          value: 'active_host_count',
          dataSourceParams: {
            searchQuery: `${WIN_BASE} ${WIN_HOST}:*`,
            query: `${WIN_BASE} ${WIN_HOST}:* | stats by (_time:${TIME_BUCKET},${WIN_HOST}) count() as host_count | stats by (_time) count() as active_host_count`
          }
        }
      ]),
      logPanel(
        { h: 3, w: 7, x: 0, y: 2 },
        { name: '事件量趋势' },
        { chartType: 'windowsEventTrend' },
        logQuery(
          WIN_BASE,
          `stats by (_time:${TIME_BUCKET}) count() as total_count, count() if (${SECURITY_EVENT_FILTER}) as security_count, count() if (${WIN_LEVEL}:"warning" OR ${WIN_LEVEL}:"error") as warning_count, count() if (${WIN_EVENT_ID}:"4625") as login_fail`
        )
      ),
      logPanel(
        { h: 3, w: 5, x: 7, y: 2 },
        { name: '通道分布' },
        { chartType: 'windowsEventPie', displayMaps: { key: 'winlog.channel', value: 'count' } },
        logQuery(
          `${WIN_BASE} ${WIN_CHANNEL}:*`,
          `stats by (${WIN_CHANNEL}) count() as count | sort by (count desc)`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 关键事件 ID' },
        logTable('windowsEventTable', [
          tableColumn('event_id', '事件 ID', { width: 90 }),
          tableColumn('event_name', '事件名称', { width: 120 }),
          tableColumn('count', '事件数', { width: 100 }),
          tableColumn('ratio', '占比', { width: 80 })
        ]),
        {
          searchQuery: `${WIN_BASE} (${SECURITY_EVENT_FILTER})`,
          query:
            `${WIN_BASE} (${SECURITY_EVENT_FILTER}) | stats by (${WIN_EVENT_ID}) count() as count | sort by (count desc) | limit 10`,
          transformMode: 'windowsEventIds'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 异常主机' },
        logTable('windowsEventTable', [
          tableColumn('winlog.computer_name', '主机', { width: 120 }),
          tableColumn('abnormal_count', '异常事件数', { width: 100 }),
          tableColumn('login_fail_count', '登录失败数', { width: 100 }),
          tableColumn('last_time', '最后发生时间', { width: 166 })
        ]),
        logQuery(
          `${WIN_BASE} ${WIN_HOST}:*`,
          `stats by (${WIN_HOST}) count() if (${ABNORMAL_EVENT_FILTER}) as abnormal_count, count() if (${WIN_EVENT_ID}:"4625") as login_fail_count, max(_time) as last_time | sort by (abnormal_count desc, login_fail_count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Top Provider' },
        {
          chartType: 'windowsEventBar',
          direction: 'horizontal',
          displayMaps: { key: 'winlog.provider_name', value: 'count' }
        },
        logQuery(
          `${WIN_BASE} ${WIN_PROVIDER}:*`,
          `stats by (${WIN_PROVIDER}) count() as count | sort by (count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近关键安全事件' },
        logTable('windowsEventTable', [
          tableColumn('_time', '时间', { width: 176 }),
          tableColumn('winlog.computer_name', '主机', { width: 120 }),
          tableColumn('winlog.user.name', '用户', { width: 92 }),
          tableColumn('winlog.event_id', '事件 ID', { width: 80 }),
          tableColumn('winlog.channel', '通道', { width: 96 }),
          tableColumn('winlog.provider_name', 'Provider', { width: 180 }),
          tableColumn('message', '消息摘要', { width: 240 })
        ]),
        logQuery(`${WIN_BASE} (${SECURITY_EVENT_FILTER})`, 'sort by (_time desc) | limit 20')
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近系统与应用异常' },
        logTable('windowsEventTable', [
          tableColumn('_time', '时间', { width: 176 }),
          tableColumn('winlog.computer_name', '主机', { width: 120 }),
          tableColumn('winlog.channel', '通道', { width: 90 }),
          tableColumn('log.level', '级别', { width: 80, render: renderEventLevel }),
          tableColumn('winlog.provider_name', 'Provider', { width: 180 }),
          tableColumn('winlog.event_id', '事件 ID', { width: 86 }),
          tableColumn('message', '消息摘要', { width: 250 })
        ]),
        logQuery(`${WIN_BASE} (${ABNORMAL_EVENT_FILTER})`, 'sort by (_time desc) | limit 20')
      )
    ]
  };
};
