import { metricDisplay } from '../../metricDisplay';

export const useExchangeConfig = () => {
  return {
    instance_type: 'exchange',
    dashboardDisplay: metricDisplay([
      { indexId: 'exchange_active_mailbox_delivery_queue_length', displayType: 'single', width: '15%', displayDimension: ['instance'] },
      { indexId: 'exchange_poison_queue_length', displayType: 'single', width: '15%', displayDimension: ['instance'] },
      { indexId: 'exchange_owa_current_unique_users', displayType: 'single', width: '15%' },
      { indexId: 'exchange_owa_requests_persec', displayType: 'single', width: '15%' },
      { indexId: 'exchange_owa_probe_result_code', displayType: 'single', width: '15%', displayDimension: ['endpoint'] }
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      Exchange: 'host'
    }
  };
};
