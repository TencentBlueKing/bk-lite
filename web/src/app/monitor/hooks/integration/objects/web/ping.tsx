import { metricDisplay } from '../../metricDisplay';

export const usePingConfig = () => {
  return {
    instance_type: 'ping',
    dashboardDisplay: metricDisplay([
      { indexId: 'ping_average_response_ms', displayType: 'single', width: '15%' },
      { indexId: 'ping_result_code', displayType: 'single', width: '15%' }
    ]),
    groupIds: {},
    collectTypes: {
      Ping: 'ping',
    },
  };
};
