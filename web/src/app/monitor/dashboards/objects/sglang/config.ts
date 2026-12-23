import { dashboardMetrics, display, formulaMetric, higherIsBetter, lowerIsBetter, metricGuide, palette } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import { percentileMetric } from '../common/percentile-metric';

const firstToken = percentileMetric({
  source: 'sglang:time_to_first_token_seconds',
  name: 'sglang_ttft',
  display_name: '首 Token 时延',
  description: '最近 5 分钟 TTFT',
  unit: 's',
});
const endToEnd = percentileMetric({
  source: 'sglang:e2e_request_latency_seconds',
  name: 'sglang_e2e',
  display_name: '端到端时延',
  description: '最近 5 分钟端到端请求时延',
  unit: 's',
});

const { metrics, field, series, card, chart } = dashboardMetrics([
  formulaMetric('sglang_running_reqs', '运行中请求数',
    display('counts', palette.blue, '当前正在处理的请求数量。'),
    "sum(sglang:num_running_reqs_gauge{__$labels__})"
  ),
  formulaMetric('sglang_queue_reqs', '排队请求数',
    display('counts', palette.gold, '当前等待队列中的请求数量。'),
    "sum(sglang:num_queue_reqs_gauge{__$labels__})"
  ),
  formulaMetric('sglang_token_usage', 'Token 用量',
    display('percent', palette.orange, 'KV/token 用量比例（0–100%）。'),
    "clamp_max(100 * avg(sglang:token_usage_gauge{__$labels__}), 100)"
  ),
  formulaMetric('sglang_cache_hit_rate', '缓存命中率',
    display('percent', palette.green, 'Prefix cache 命中率（0–100%）。'),
    "clamp_max(100 * avg(sglang:cache_hit_rate_gauge{__$labels__}), 100)"
  ),
  formulaMetric('sglang_prompt_tokens_rate', 'Prefill Token 速率',
    display('cps', palette.teal, '最近 5 分钟 prefill token 处理速率。'),
    "sum(rate(sglang:prompt_tokens_total_counter{__$labels__}[5m]))"
  ),
  formulaMetric('sglang_generation_tokens_rate', '生成 Token 速率',
    display('cps', palette.green, '最近 5 分钟生成 token 速率。'),
    "sum(rate(sglang:generation_tokens_total_counter{__$labels__}[5m]))"
  ),
  formulaMetric('sglang_gen_throughput', '生成吞吐',
    display('cps', palette.indigo, '当前生成吞吐（token/s）。'),
    "sum(sglang:gen_throughput_gauge{__$labels__})"
  ),
  firstToken(99, '#597ef7'),
  endToEnd(99, '#ff4d4f'),
  firstToken(50, '#91caff'),
  firstToken(90, '#4096ff'),
  formulaMetric('sglang_ttft_avg', '首 Token 时延均值',
    display('s', '#69b1ff', '最近 5 分钟 TTFT 均值。'),
    'sum(rate(sglang:time_to_first_token_seconds_sum{__$labels__}[5m])) / sum(rate(sglang:time_to_first_token_seconds_count{__$labels__}[5m]))'
  ),
  endToEnd(50, '#ffa39e'),
  endToEnd(90, '#ff7875'),
  formulaMetric('sglang_e2e_avg', '端到端时延均值',
    display('s', '#ff9c6e', '最近 5 分钟端到端请求时延均值。'),
    'sum(rate(sglang:e2e_request_latency_seconds_sum{__$labels__}[5m])) / sum(rate(sglang:e2e_request_latency_seconds_count{__$labels__}[5m]))'
  )
]);

export const SGLANG_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'sglang',
  pageTitle: 'SGLang 监控仪表盘',
  objectFallbackName: 'SGLang',
  instanceType: 'sglang',
  collectionStatusQuery:
    "count({instance_type='sglang', collect_type='bkpull', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'bkpull', 'Prometheus'],
  metrics,
  summaryCards: [
    card('sglang_running_reqs', {
      icon: 'api',
      ...lowerIsBetter,
      guide: metricGuide('运行中请求', '正在处理的请求数，与排队同步抬升时需关注服务容量。'),
      footer: [field('sglang_queue_reqs', '排队请求')]
    }),
    card('sglang_queue_reqs', {
      icon: 'api',
      ...lowerIsBetter,
      guide: metricGuide('排队请求', '等待队列长度，持续非零说明请求已积压。'),
      footer: [field('sglang_running_reqs', '运行中')]
    }),
    card('sglang_token_usage', {
      icon: 'node',
      ...lowerIsBetter,
      guide: 'KV/token 占用比例，接近满载时更容易排队。',
      footer: [field('sglang_cache_hit_rate')]
    }),
    card('sglang_cache_hit_rate', {
      icon: 'node',
      ...higherIsBetter,
      guide: metricGuide('缓存命中', 'Prefix cache 命中率越高，prefill 成本通常越低。'),
      footer: [field('sglang_gen_throughput')]
    }),
    card('sglang_gen_throughput', {
      icon: 'api',
      ...higherIsBetter,
      guide: '当前生成吞吐（token/s），反映即时 decode 能力。',
      footer: [
        field('sglang_ttft_p90', 'TTFT P90'),
        field('sglang_e2e_p90', 'E2E P90')
      ]
    })
  ],
  charts: [
    chart({
      title: '请求队列趋势',
      subtitle: '运行中 / 排队',
      guide: metricGuide('队列趋势', '运行中与排队请求随时间变化，排队抬升即需扩容或限流。'),
      series: [
        series('sglang_running_reqs', '运行中'),
        series('sglang_queue_reqs', '排队')
      ]
    }),
    {
      title: 'Token 吞吐趋势',
      subtitle: 'Prefill / Generation / 即时吞吐',
      metric: 'sglang_generation_tokens_rate',
      guide: metricGuide('Token 吞吐', 'Prefill、累计生成速率与即时吞吐对比。'),
      series: [
        series('sglang_prompt_tokens_rate', 'Prefill'),
        series('sglang_generation_tokens_rate', 'Generation'),
        series('sglang_gen_throughput', '即时吞吐')
      ]
    },
    {
      title: 'TTFT 多分位',
      subtitle: 'P50 / P90 / P99 / 均值',
      metric: 'sglang_ttft_p99',
      guide: metricGuide('TTFT', '首 token 时延多分位，对齐官方 Grafana 时延盘。'),
      series: [
        series('sglang_ttft_p50', 'P50'),
        series('sglang_ttft_p90', 'P90'),
        series('sglang_ttft_p99', 'P99'),
        series('sglang_ttft_avg', '均值')
      ]
    },
    {
      title: 'E2E 多分位',
      subtitle: 'P50 / P90 / P99 / 均值',
      metric: 'sglang_e2e_p99',
      guide: metricGuide('E2E', '端到端请求时延多分位，反映完整请求体验。'),
      series: [
        series('sglang_e2e_p50', 'P50'),
        series('sglang_e2e_p90', 'P90'),
        series('sglang_e2e_p99', 'P99'),
        series('sglang_e2e_avg', '均值')
      ]
    }
  ],
  statusPanels: [],
  details: [],
  ringPanels: [
    {
      title: '请求队列分布',
      subtitle: '运行中 / 排队',
      centerMetric: 'sglang_running_reqs',
      centerCaption: '运行中',
      centerUnit: 'counts',
      // 空闲实例 gauge 常为 0；全 0 占比无业务含义，与时延等面板统一为空态。
      emptyWhenAllZero: true,
      guide: metricGuide('队列分布', '运行中与排队请求占比，排队段扩大表示调度压力升高。'),
      segments: [
        {
          label: '运行中',
          metric: 'sglang_running_reqs',
          color: '#2f6bff',
          unit: 'counts'
        },
        {
          label: '排队',
          metric: 'sglang_queue_reqs',
          color: '#faad14',
          unit: 'counts'
        }
      ]
    }
  ],
  barPanels: []
};
