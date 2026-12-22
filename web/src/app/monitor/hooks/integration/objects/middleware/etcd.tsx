import { metricDisplay } from '../../metricDisplay';

export const useEtcdBkpullConfig = () => {
  return {
    instance_type: 'etcd',
    dashboardDisplay: metricDisplay([
      { indexId: 'etcd_server_has_leader_gauge', displayType: 'single', width: '15%' },
      { indexId: 'etcd_backend_allocated_usage_percent', displayType: 'single', width: '15%' },
      { indexId: 'etcd_server_proposals_apply_lag', displayType: 'lineChart', width: '32%' },
      { indexId: 'etcd_disk_wal_fsync_p99_seconds', displayType: 'lineChart', width: '32%' }
    ]),
    groupIds: {},
    collectTypes: {
      Etcd: 'bkpull',
    },
  };
};
