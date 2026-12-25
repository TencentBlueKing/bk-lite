import { metricObject, metricTiles } from '../../metricDisplay';

export const useLlamaServerBkpullConfig = () => metricObject('llamaserver', {}, [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'llamacpp:requests_processing_gauge',
    'llamacpp:requests_deferred_gauge',
    'llamacpp:kv_cache_usage_ratio_gauge'
  ),
  { indexId: 'llamacpp:predicted_tokens_seconds_gauge', displayType: 'lineChart', width: '32%' }
], { LlamaServer: 'bkpull' });
