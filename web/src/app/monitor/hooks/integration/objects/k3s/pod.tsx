import { podDisplay } from '../../kubernetesDisplay';

export const usePodConfig = () => {
  return {
    instance_type: 'k3s',
    dashboardDisplay: podDisplay(),
    groupIds: {
      list: ['pod'],
      default: ['pod']
    },
    collectTypes: {
      K3S: 'k3s'
    }
  };
};
