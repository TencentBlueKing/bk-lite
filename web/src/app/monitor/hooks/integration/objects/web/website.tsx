import { metricObject, groupByFields, metricTiles } from '../../metricDisplay';

export const useWebsiteConfig = () => metricObject('web', groupByFields('instance_id'), [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'http_node_success_rate',
    'http_response_response_time',
    'http_ssl'
  ),
  ...metricTiles({ displayType: 'lineChart', width: '48%' }, 'http_status_code', 'http_dns.lookup.time')
], { Website: 'web' });
