import { metricDisplay } from '../../metricDisplay';

export const useTcpPortConfig = () => {
  return {
    instance_type: 'tcp',
    dashboardDisplay: metricDisplay([
      { indexId: 'net_response_response_time', displayType: 'single', width: '15%' },
      { indexId: 'net_response_result_code', displayType: 'single', width: '15%' }
    ]),
    groupIds: {},
    collectTypes: {
      TCPPort: 'tcp',
    },
  };
};
