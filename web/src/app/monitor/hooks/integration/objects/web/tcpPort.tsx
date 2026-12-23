import { metricObject, metricTiles } from '../../metricDisplay';

export const useTcpPortConfig = () => metricObject('tcp', {}, metricTiles(
  { displayType: 'single', width: '15%' },
  'net_response_response_time',
  'net_response_result_code'
), { TCPPort: 'tcp' });
