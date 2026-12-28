import { metricObject, metricTiles } from '../../metricDisplay';

export const useEtcdBkpullConfig = () => metricObject('etcd', {}, [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'etcd_server_has_leader_gauge',
    'etcd_backend_allocated_usage_percent'
  ),
  ...metricTiles(
    { displayType: 'lineChart', width: '32%' },
    'etcd_server_proposals_apply_lag',
    'etcd_disk_wal_fsync_p99_seconds'
  )
], { Etcd: 'bkpull' });
