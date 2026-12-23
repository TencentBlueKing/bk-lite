import { metricObject, metricTiles } from '../../metricDisplay';

export const useSglangBkpullConfig = () => metricObject('sglang', {}, [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'sglang:num_running_reqs_gauge',
    'sglang:num_queue_reqs_gauge',
    'sglang:token_usage_gauge'
  ),
  { indexId: 'sglang:generation_tokens_total_counter_rate', displayType: 'lineChart', width: '32%' }
], { SGLang: 'bkpull' });
