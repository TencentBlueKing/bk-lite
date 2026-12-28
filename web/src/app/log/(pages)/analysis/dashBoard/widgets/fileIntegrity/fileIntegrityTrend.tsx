import { createCountTrend } from '../countTrend';

const FileIntegrityTrend = createCountTrend({
  formatTick: (value) => {
    if (!Number.isFinite(value)) return '--';
    if (Math.abs(value) >= 1000) return `${(value / 1000).toFixed(1)}k`;
    return String(Math.round(value));
  },
  series: (colors) => [
    { name: '新增', field: 'created_count', type: 'bar', color: colors.success, width: 10 },
    { name: '修改', field: 'updated_count', type: 'bar', color: colors.series[5], width: 10 },
    { name: '删除', field: 'deleted_count', type: 'bar', color: colors.danger, width: 10 },
    { name: '权限变更', field: 'permission_count', type: 'line', color: colors.warning, yAxisIndex: 1 }
  ]
});

export default FileIntegrityTrend;
