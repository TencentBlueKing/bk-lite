import { nodeTiles } from '../../kubernetesDisplay';
import { groupByFields, metricObject } from '../../metricDisplay';

export const useNodeConfig = () =>
  metricObject('k3s', groupByFields('node'), nodeTiles(), { K3S: 'k3s' });
