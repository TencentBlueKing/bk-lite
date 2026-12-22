import { nodeDisplay } from '../../kubernetesDisplay';

export const useNodeConfig = () => {
  return {
    instance_type: 'k8s',
    dashboardDisplay: nodeDisplay(),
    groupIds: {
      list: ['node'],
      default: ['node']
    },
    collectTypes: {
      K8S: 'k8s'
    }
  };
};
