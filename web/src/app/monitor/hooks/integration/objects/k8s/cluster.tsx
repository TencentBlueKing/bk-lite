import { clusterTiles } from '../../kubernetesDisplay';
import { groupByFields, metricObject } from '../../metricDisplay';

export const useClusterConfig = () =>
  metricObject('k8s', groupByFields('instance_id'), clusterTiles('k8s_cluster'), { K8S: 'k8s' });
