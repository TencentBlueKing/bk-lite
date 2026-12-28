import { podTiles } from '../../kubernetesDisplay';
import { groupByFields, metricObject } from '../../metricDisplay';

export const usePodConfig = () =>
  metricObject('k8s', groupByFields('uid'), podTiles(), { K8S: 'k8s' });
