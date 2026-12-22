import { podDisplay } from '../../kubernetesDisplay';

export const usePodConfig = () => {
  return {
    instance_type: 'k8s',
    dashboardDisplay: podDisplay(),
    groupIds: {
      list: ['uid'],
      default: ['uid']
    },
    collectTypes: {
      K8S: 'k8s'
    }
  };
};
