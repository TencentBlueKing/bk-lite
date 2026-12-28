import { metricObject, groupByFields, metricTiles } from '../../metricDisplay';

export const useIisConfig = () => metricObject('iis', groupByFields('instance_id'), [
  ...metricTiles(
    { displayType: 'single', width: '15%', displayDimension: ['instance'] },
    'iis_current_connections',
    'iis_total_method_requests_persec',
    'iis_queue_current_size',
    'iis_recent_worker_process_failures'
  ),
  { indexId: 'iis_site_probe_result_code', displayType: 'single', width: '15%', displayDimension: ['endpoint'] }
], { IIS: 'host' });
