import { metricDisplay } from '../../metricDisplay';

export const useWebsiteConfig = () => {
  return {
    instance_type: 'web',
    dashboardDisplay: metricDisplay([
      { indexId: 'http_node_success_rate', displayType: 'single', width: '15%' },
      { indexId: 'http_response_response_time', displayType: 'single', width: '15%' },
      { indexId: 'http_ssl', displayType: 'single', width: '15%' },
      { indexId: 'http_status_code', displayType: 'lineChart', width: '48%' },
      { indexId: 'http_dns.lookup.time', displayType: 'lineChart', width: '48%' }
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id'],
    },
    collectTypes: {
      Website: 'web',
    },
  };
};
