import { nodeDisplay } from '../../kubernetesDisplay';

export const useNodeConfig = () => {
  return {
    instance_type: 'k3s',
    dashboardDisplay: nodeDisplay(),
    groupIds: {
      list: ['node'],
      default: ['node']
    },
    collectTypes: {
      K3S: 'k3s'
    }
  };
};
