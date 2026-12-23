import { metricObject, groupByFields, metricTiles } from '../../metricDisplay';

export const useExchangeConfig = () => metricObject('exchange', groupByFields('instance_id'), [
  ...metricTiles(
    { displayType: 'single', width: '15%', displayDimension: ['instance'] },
    'exchange_active_mailbox_delivery_queue_length',
    'exchange_poison_queue_length'
  ),
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'exchange_owa_current_unique_users',
    'exchange_owa_requests_persec'
  ),
  { indexId: 'exchange_owa_probe_result_code', displayType: 'single', width: '15%', displayDimension: ['endpoint'] }
], { Exchange: 'host' });
