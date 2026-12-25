import { useAccessLogDashboard } from './useAccessLogDashboard';

export const useApacheDashboard = () => useAccessLogDashboard({
  type: 'apache',
  label: 'Apache',
  sourceField: 'apache.access.remote_ip',
  sourceTitle: 'Top 异常客户端 IP',
  errorColumn: { title: '客户端', dataIndex: 'apache.error.client', width: 120 }
});
