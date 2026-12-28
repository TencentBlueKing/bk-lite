import { nodeTiles } from '../../kubernetesDisplay';
import { groupByFields, metricObject } from '../../metricDisplay';

export const useNodeConfig = () =>
  metricObject('k8s', groupByFields('node'), nodeTiles(), { K8S: 'k8s' });
