import { clusterTiles } from '../../kubernetesDisplay';
import { groupByFields, metricObject } from '../../metricDisplay';

export const useClusterConfig = () =>
  metricObject('k3s', groupByFields('instance_id'), clusterTiles('k3s_cluster'), { K3S: 'k3s' });
