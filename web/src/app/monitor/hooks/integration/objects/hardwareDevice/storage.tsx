import { metricObject, groupByFields, metricTiles } from '../../metricDisplay';

export const useStorageConfig = () => metricObject('storage', groupByFields('instance_id'), metricTiles(
  { displayType: 'single', width: '24%' },
  'sangfor_eds_cluster_host_num',
  'sangfor_eds_cluster_physical_usage_percent',
  'sangfor_eds_cluster_total_physical_bytes',
  'sangfor_eds_cluster_used_physical_bytes',
  'sangfor_eds_block_pool_usage_rate',
  'sangfor_eds_capacity_pool_usage_rate',
  'sangfor_eds_cluster_abnormal_manage_nic_num'
), { 'Storage Sangfor EDS SNMP': 'snmp_storage_sangfor_eds' });
