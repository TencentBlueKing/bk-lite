import { metricObject, metricTiles } from '../../metricDisplay';

export const usePingConfig = () => metricObject('ping', {}, metricTiles(
  { displayType: 'single', width: '15%' },
  'ping_average_response_ms',
  'ping_result_code'
), { Ping: 'ping' });
