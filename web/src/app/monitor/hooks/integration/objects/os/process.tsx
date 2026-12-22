import { metricDisplay } from '../../metricDisplay';

export const useProcessConfig = () => {
  return {
    instance_type: 'process',
    dashboardDisplay: metricDisplay([
      { indexId: 'process_alive', displayType: 'single', width: '15%', displayDimension: ['process_name'] },
      { indexId: 'process_cpu_usage', displayType: 'single', width: '15%', displayDimension: ['process_name'] },
      { indexId: 'process_mem_usage', displayType: 'single', width: '15%', displayDimension: ['process_name'] },
      { indexId: 'process_port_alive', displayType: 'single', width: '15%', displayDimension: ['process_name'] },
      { indexId: 'process_num_threads', displayType: 'single', width: '15%', displayDimension: ['process_name'] },
      { indexId: 'process_memory_rss', displayType: 'single', width: '15%', displayDimension: ['process_name'] },
      { indexId: 'process_num_fds', displayType: 'single', width: '15%', displayDimension: ['process_name'] }
    ]),
    groupIds: {
      list: ['instance_id', 'process_name'],
      default: ['instance_id', 'process_name']
    },
    collectTypes: {
      Process: 'host',
      'Process Remote': 'http',
      'Process WMI': 'http'
    }
  };
};
