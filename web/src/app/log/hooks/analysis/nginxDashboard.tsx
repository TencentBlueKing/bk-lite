import { useAccessLogDashboard } from './useAccessLogDashboard';

export const useNginxDashboard = () => useAccessLogDashboard({
  type: 'nginx',
  label: 'Nginx',
  sourceField: 'nginx.access.referrer',
  sourceTitle: 'Top 异常来源页面',
  errorColumn: { title: '连接 ID', dataIndex: 'nginx.error.connection_id', width: 110 }
});
