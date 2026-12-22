import { clusterDisplay } from '../../kubernetesDisplay';

export const useClusterConfig = () => {
  return {
    instance_type: 'k3s',
    dashboardDisplay: clusterDisplay('k3s_cluster'),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      K3S: 'k3s'
    }
  };
};
