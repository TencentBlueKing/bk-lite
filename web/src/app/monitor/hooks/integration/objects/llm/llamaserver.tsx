import { metricDisplay } from '../../metricDisplay';

export const useLlamaServerBkpullConfig = () => {
  return {
    instance_type: 'llamaserver',
    dashboardDisplay: metricDisplay([
      { indexId: 'llamacpp:requests_processing_gauge', displayType: 'single', width: '15%' },
      { indexId: 'llamacpp:requests_deferred_gauge', displayType: 'single', width: '15%' },
      { indexId: 'llamacpp:kv_cache_usage_ratio_gauge', displayType: 'single', width: '15%' },
      { indexId: 'llamacpp:predicted_tokens_seconds_gauge', displayType: 'lineChart', width: '32%' }
    ]),
    groupIds: {},
    collectTypes: {
      LlamaServer: 'bkpull',
    },
  };
};
