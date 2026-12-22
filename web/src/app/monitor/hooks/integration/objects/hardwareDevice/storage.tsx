import { metricDisplay } from '../../metricDisplay';

export const useStorageConfig = () => {
  return {
    instance_type: 'storage',
    dashboardDisplay: metricDisplay([
      { indexId: 'sangfor_eds_cluster_host_num', displayType: 'single', width: '24%' },
      { indexId: 'sangfor_eds_cluster_physical_usage_percent', displayType: 'single', width: '24%' },
      { indexId: 'sangfor_eds_cluster_total_physical_bytes', displayType: 'single', width: '24%' },
      { indexId: 'sangfor_eds_cluster_used_physical_bytes', displayType: 'single', width: '24%' },
      { indexId: 'sangfor_eds_block_pool_usage_rate', displayType: 'single', width: '24%' },
      { indexId: 'sangfor_eds_capacity_pool_usage_rate', displayType: 'single', width: '24%' },
      { indexId: 'sangfor_eds_cluster_abnormal_manage_nic_num', displayType: 'single', width: '24%' }
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      'Storage Sangfor EDS SNMP': 'snmp_storage_sangfor_eds'
    }
  };
};
