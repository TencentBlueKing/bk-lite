import { metricDisplay } from '../../metricDisplay';

export const useVllmBkpullConfig = () => {
  return {
    instance_type: 'vllm',
    dashboardDisplay: metricDisplay([
      { indexId: 'vllm:num_requests_running_gauge', displayType: 'single', width: '15%' },
      { indexId: 'vllm:num_requests_waiting_gauge', displayType: 'single', width: '15%' },
      { indexId: 'vllm:kv_cache_usage_perc_gauge', displayType: 'single', width: '15%' },
      { indexId: 'vllm:generation_tokens_total_counter_rate', displayType: 'lineChart', width: '32%' }
    ]),
    groupIds: {},
    collectTypes: {
      VLLM: 'bkpull',
    },
  };
};
