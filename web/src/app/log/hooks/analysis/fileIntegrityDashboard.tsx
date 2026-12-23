import { tableColumn } from '@/components/custom-table/tableColumn';
import { useTranslation } from '@/utils/i18n';
import { countMetric, logKpiRow, logPanel, logQuery, logTable } from './logPanel';

const FIM_BASE =
  'collect_type:"file_integrity" service.name:"bk-lite-analysis-sample" event.dataset:"file_integrity"';
const FIM_ACTION = 'file_action';
const FIM_PATH = 'file_path';
const FIM_HOST = 'host.name';
const TIME_BUCKET = '${_time}';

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

const renderActionTag = (value: unknown) => {
  const key = String(value || '').trim().toLowerCase();
  const metaMap: Record<string, { label: string; text: string; background: string }> = {
    created: { label: '新增', text: '#52c41a', background: 'rgba(82, 196, 26, 0.12)' },
    updated: { label: '修改', text: '#722ed1', background: 'rgba(114, 46, 209, 0.12)' },
    deleted: { label: '删除', text: '#f5222d', background: 'rgba(245, 34, 45, 0.12)' },
    permission_changed: {
      label: '权限变更',
      text: '#fa8c16',
      background: 'rgba(250, 140, 22, 0.12)'
    }
  };
  const meta = metaMap[key] || {
    label: String(value || '--'),
    text: '#5a6d7f',
    background: 'rgba(90, 109, 127, 0.12)'
  };

  return renderTag(meta.label, meta.text, meta.background, 60);
};

export const useFileIntegrityDashboard = () => {
  const { t } = useTranslation();

  return {
    name: '文件完整性监控',
    desc: '',
    id: 'mock-file-integrity',
    category: 'middleware',
    categoryName: t('log.analysis.category.middleware'),
    collectTypeName: 'file_integrity',
    filters: { group: true, instance: true },
    other: {},
    view_sets: [
      ...logKpiRow('fileIntegrityKpiCard', 3, [
        {
          caption: { name: '总变更数', description: '总变更次数（次）' },
          color: 'primary',
          ...countMetric(FIM_BASE, 'total_count')
        },
        {
          caption: { name: '新增文件数', description: '新增文件数量（次）' },
          color: 'success',
          ...countMetric(FIM_BASE, 'created_count', `${FIM_ACTION}:"created"`)
        },
        {
          caption: { name: '修改文件数', description: '修改文件数量（次）' },
          color: 'accent',
          ...countMetric(FIM_BASE, 'updated_count', `${FIM_ACTION}:"updated"`)
        },
        {
          caption: { name: '删除文件数', description: '删除文件数量（次）' },
          color: 'danger',
          ...countMetric(FIM_BASE, 'deleted_count', `${FIM_ACTION}:"deleted"`)
        }
      ]),
      logPanel(
        { h: 3, w: 8, x: 0, y: 2 },
        { name: '文件变更趋势' },
        { chartType: 'fileIntegrityTrend' },
        logQuery(
          FIM_BASE,
          `stats by (_time:${TIME_BUCKET}) count() if (${FIM_ACTION}:"created") as created_count, count() if (${FIM_ACTION}:"updated") as updated_count, count() if (${FIM_ACTION}:"deleted") as deleted_count, count() if (${FIM_ACTION}:"permission_changed") as permission_count`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 2 },
        { name: '变更类型分布' },
        { chartType: 'fileIntegrityPie', displayMaps: { key: 'file_action', value: 'count' } },
        logQuery(
          `${FIM_BASE} ${FIM_ACTION}:*`,
          `stats by (${FIM_ACTION}) count() as count | sort by (count desc)`
        )
      ),
      logPanel(
        { h: 3, w: 4, x: 0, y: 5 },
        { name: 'Top 高频变更路径' },
        logTable('fileIntegrityTable', [
          tableColumn('file_path', '路径', { width: 210 }),
          tableColumn('change_count', '变更次数（次）', { width: 110 }),
          tableColumn('ratio', '占比', { width: 86 })
        ], { showIndex: true }),
        {
          searchQuery: `${FIM_BASE} ${FIM_PATH}:*`,
          query: `${FIM_BASE} ${FIM_PATH}:* | stats by (${FIM_PATH}) count() as change_count | sort by (change_count desc) | limit 10`,
          transformMode: 'topRatios',
          countField: 'change_count'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 4, y: 5 },
        { name: 'Top 变更主机' },
        logTable('fileIntegrityTable', [
          tableColumn('host.name', '主机', { width: 140 }),
          tableColumn('change_count', '变更次数（次）', { width: 110 }),
          tableColumn('ratio', '占比', { width: 86 })
        ], { showIndex: true }),
        {
          searchQuery: `${FIM_BASE} ${FIM_HOST}:*`,
          query: `${FIM_BASE} ${FIM_HOST}:* | stats by (${FIM_HOST}) count() as change_count | sort by (change_count desc) | limit 10`,
          transformMode: 'topRatios',
          countField: 'change_count'
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 5 },
        { name: 'Top 删除文件路径' },
        logTable('fileIntegrityTable', [
          tableColumn('file_path', '路径', { width: 210 }),
          tableColumn('deleted_count', '删除次数（次）', { width: 120 }),
          tableColumn('last_change_time', '最近删除时间', { width: 166 })
        ], { showIndex: true }),
        logQuery(
          `${FIM_BASE} ${FIM_ACTION}:"deleted" ${FIM_PATH}:*`,
          `stats by (${FIM_PATH}) count() as deleted_count, max(_time) as last_change_time | sort by (deleted_count desc) | limit 10`
        )
      ),
      logPanel(
        { h: 4, w: 6, x: 0, y: 8 },
        { name: '最近文件变更明细' },
        logTable('fileIntegrityTable', [
          tableColumn('_time', '时间', { width: 166 }),
          tableColumn('host.name', '主机', { width: 82 }),
          tableColumn('file_action', '动作', { width: 88, render: renderActionTag }),
          tableColumn('file_path', '路径', { width: 210 }),
          tableColumn('user.name', 'owner', { width: 88 }),
          tableColumn('group.name', 'group', { width: 88 }),
          tableColumn('file.mode', 'mode', { width: 96 }),
          tableColumn('mtime', 'mtime', { width: 166 }),
          tableColumn('hash.sha256', 'hash', { width: 150 })
        ]),
        { searchQuery: FIM_BASE, query: `${FIM_BASE} | sort by (_time desc) | limit 20` }
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 8 },
        { name: '最近删除/修改明细' },
        logTable('fileIntegrityTable', [
          tableColumn('_time', '时间', { width: 166 }),
          tableColumn('host.name', '主机', { width: 82 }),
          tableColumn('file_action', '动作', { width: 88, render: renderActionTag }),
          tableColumn('file_path', '路径', { width: 180 }),
          tableColumn('user.name', 'owner', { width: 88 }),
          tableColumn('group.name', 'group', { width: 88 }),
          tableColumn('file.mode', 'mode', { width: 96 }),
          tableColumn('hash.sha256', 'hash', { width: 140 })
        ]),
        logQuery(
          `${FIM_BASE} (${FIM_ACTION}:"deleted" OR ${FIM_ACTION}:"updated")`,
          'sort by (_time desc) | limit 20'
        )
      )
    ]
  };
};
