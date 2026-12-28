import { metricObject, metricTiles } from '../../metricDisplay';

export const useVllmBkpullConfig = () => metricObject('vllm', {}, [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'vllm:num_requests_running_gauge',
    'vllm:num_requests_waiting_gauge',
    'vllm:kv_cache_usage_perc_gauge'
  ),
  { indexId: 'vllm:generation_tokens_total_counter_rate', displayType: 'lineChart', width: '32%' }
], { VLLM: 'bkpull' });
