import { metricObject, groupByFields, metricTiles } from '../../metricDisplay';

export const useProcessConfig = () => metricObject('process', groupByFields('instance_id', 'process_name'), metricTiles(
  { displayType: 'single', width: '15%', displayDimension: ['process_name'] },
  'process_alive',
  'process_cpu_usage',
  'process_mem_usage',
  'process_port_alive',
  'process_num_threads',
  'process_memory_rss',
  'process_num_fds'
), { Process: 'host', 'Process Remote': 'http', 'Process WMI': 'http' });
