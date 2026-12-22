import { metricDisplay } from '../../metricDisplay';

export const useSglangBkpullConfig = () => {
  return {
    instance_type: 'sglang',
    dashboardDisplay: metricDisplay([
      { indexId: 'sglang:num_running_reqs_gauge', displayType: 'single', width: '15%' },
      { indexId: 'sglang:num_queue_reqs_gauge', displayType: 'single', width: '15%' },
      { indexId: 'sglang:token_usage_gauge', displayType: 'single', width: '15%' },
      { indexId: 'sglang:generation_tokens_total_counter_rate', displayType: 'lineChart', width: '32%' }
    ]),
    groupIds: {},
    collectTypes: {
      SGLang: 'bkpull',
    },
  };
};
