import { metricDisplay } from '../../metricDisplay';

export const useIisConfig = () => {
  return {
    instance_type: 'iis',
    dashboardDisplay: metricDisplay([
      { indexId: 'iis_current_connections', displayType: 'single', width: '15%', displayDimension: ['instance'] },
      { indexId: 'iis_total_method_requests_persec', displayType: 'single', width: '15%', displayDimension: ['instance'] },
      { indexId: 'iis_queue_current_size', displayType: 'single', width: '15%', displayDimension: ['instance'] },
      { indexId: 'iis_recent_worker_process_failures', displayType: 'single', width: '15%', displayDimension: ['instance'] },
      { indexId: 'iis_site_probe_result_code', displayType: 'single', width: '15%', displayDimension: ['endpoint'] }
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      IIS: 'host'
    }
  };
};
