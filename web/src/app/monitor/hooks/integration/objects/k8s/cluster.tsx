import { clusterDisplay } from '../../kubernetesDisplay';

export const useClusterConfig = () => {
  return {
    instance_type: 'k8s',
    dashboardDisplay: clusterDisplay('k8s_cluster'),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      K8S: 'k8s'
    }
  };
};
