import { basicObjectConfig } from '../basicObjectConfig';

export const useZookeeperConfig = basicObjectConfig('zookeeper', {
  'Zookeeper-Exporter': 'exporter',
  Zookeeper: 'middleware',
});
