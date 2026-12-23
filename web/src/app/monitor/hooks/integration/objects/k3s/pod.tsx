import { podTiles } from '../../kubernetesDisplay';
import { groupByFields, metricObject } from '../../metricDisplay';

export const usePodConfig = () =>
  metricObject('k3s', groupByFields('pod'), podTiles(), { K3S: 'k3s' });
