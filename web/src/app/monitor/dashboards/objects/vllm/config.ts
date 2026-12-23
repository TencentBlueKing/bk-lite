import { dashboardMetrics, display, formulaMetric, instanceSum, palette } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import { telegrafHistogramQuantile as histQuantile } from '../../shared/utils/telegrafHistogram';
import { percentileMetric } from '../common/percentile-metric';

const endToEnd = percentileMetric({
  source: 'vllm:e2e_request_latency_seconds',
  name: 'vllm_e2e',
  display_name: '端到端时延',
  description: '最近 5 分钟端到端请求时延',
  unit: 's',
});
const promptTokens = percentileMetric({
  source: 'vllm:request_prompt_tokens',
  name: 'vllm_prompt_tokens',
  display_name: '输入 Token 长度',
  description: '最近 5 分钟请求 prompt token 数',
  unit: 'counts',
});
const generationTokens = percentileMetric({
  source: 'vllm:request_generation_tokens',
  name: 'vllm_generation_tokens',
  display_name: '输出 Token 长度',
  description: '最近 5 分钟请求生成 token 数',
  unit: 'counts',
});

const { metrics, series, card, chart } = dashboardMetrics([
  instanceSum('vllm_requests_running', '运行中请求数',
    display('counts', palette.blue, '当前正在模型执行批次中的请求数量。'),
    'vllm:num_requests_running_gauge'
  ),
  instanceSum('vllm_requests_waiting', '排队请求数',
    display('counts', palette.gold, '当前等待调度容量的请求数量。'),
    'vllm:num_requests_waiting_gauge'
  ),
  formulaMetric('vllm_kv_cache_usage', 'KV 缓存占用',
    display('percent', palette.orange, '已使用 KV cache 块占比（0–100%）。'),
    'clamp_max(100 * max by (instance_id) (vllm:kv_cache_usage_perc_gauge{__$labels__}), 100)'
  ),
  formulaMetric('vllm_ttft_p95', '首 Token 时延 P95',
    display('s', palette.indigo, '最近 5 分钟 Time-to-First-Token（TTFT）P95。'),
    histQuantile('vllm:time_to_first_token_seconds', '0.95')
  ),
  formulaMetric('vllm_tpot_p95', 'TPOT P95',
    display('s', palette.purple, '最近 5 分钟 ITL / TPOT P95（逐 Token 时延）。'),
    histQuantile('vllm:inter_token_latency_seconds', '0.95')
  ),
  formulaMetric('vllm_qps', 'QPS',
    display('cps', palette.green, '最近 5 分钟成功完成请求速率。'),
    'sum by (instance_id) (rate(vllm:request_success_total_counter{__$labels__}[5m]))'
  ),
  formulaMetric('vllm_queue_p95', '排队时延 P95',
    display('s', palette.gold, '最近 5 分钟请求排队时延 P95。'),
    histQuantile('vllm:request_queue_time_seconds', '0.95')
  ),
  formulaMetric('vllm_prefill_p95', 'Prefill 时延 P95',
    display('s', palette.teal, '最近 5 分钟 Prefill 时延 P95。'),
    histQuantile('vllm:request_prefill_time_seconds', '0.95')
  ),
  formulaMetric('vllm_decode_p95', 'Decode 时延 P95',
    display('s', palette.lavender, '最近 5 分钟 Decode 时延 P95。'),
    histQuantile('vllm:request_decode_time_seconds', '0.95')
  ),
  formulaMetric('vllm_itl_p99', '逐 Token 时延 P99',
    display('s', '#531dab', '最近 5 分钟 ITL P99。'),
    histQuantile('vllm:inter_token_latency_seconds', '0.99')
  ),
  endToEnd(95, '#ff7875'),
  endToEnd(99, '#ff4d4f'),
  {
    name: 'vllm_input_tpm',
    display_name: '输入 TPM',
    description: '最近 5 分钟 prompt token 吞吐。',
    unit: 'tpm',
    // tokens/min = rate * 60；不要套用 Grafana Output TPM *6。
    query:
        'sum by (instance_id) (rate(vllm:prompt_tokens_total_counter{__$labels__}[5m])) * 60',
    color: '#13c2c2'
  },
  {
    name: 'vllm_output_tpm',
    display_name: '输出 TPM',
    description: '最近 5 分钟 generation token 吞吐。',
    unit: 'tpm',
    // tokens/min = rate * 60；不要套用 Grafana Output TPM *6。
    query:
        'sum by (instance_id) (rate(vllm:generation_tokens_total_counter{__$labels__}[5m])) * 60',
    color: '#27c274'
  },
  promptTokens(50, '#5cdbd3'),
  promptTokens(90, '#13c2c2'),
  promptTokens(99, '#08979c'),
  formulaMetric('vllm_prompt_tokens_avg', '输入 Token 长度均值',
    display('counts', '#006d75', '最近 5 分钟请求 prompt token 数均值。'),
    'sum by (instance_id) (rate(vllm:request_prompt_tokens_sum{__$labels__}[5m])) / sum by (instance_id) (rate(vllm:request_prompt_tokens_count{__$labels__}[5m]))'
  ),
  generationTokens(50, '#95de64'),
  generationTokens(90, '#73d13d'),
  generationTokens(99, '#52c41a'),
  formulaMetric('vllm_generation_tokens_avg', '输出 Token 长度均值',
    display('counts', '#389e0d', '最近 5 分钟请求生成 token 数均值。'),
    'sum by (instance_id) (rate(vllm:request_generation_tokens_sum{__$labels__}[5m])) / sum by (instance_id) (rate(vllm:request_generation_tokens_count{__$labels__}[5m]))'
  )
]);

export const VLLM_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'vllm',
  pageTitle: 'vLLM 监控仪表盘',
  objectFallbackName: 'VLLM',
  instanceType: 'vllm',
  collectionStatusQuery:
    "count({instance_type='vllm', collect_type='bkpull', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'bkpull', 'Prometheus'],
  metrics,
  summaryCards: [
    card('vllm_requests_waiting', {
      icon: 'api',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [
        {
          label: '排队请求',
          detail: '等待调度的请求数。'
        }
      ],
      footer: [
        { label: '运行中', metric: 'vllm_requests_running', unit: 'counts' },
        { label: '排队时延 P95', metric: 'vllm_queue_p95', unit: 's' }
      ]
    }),
    card('vllm_ttft_p95', {
      icon: 'clock',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [
        {
          label: 'TTFT P95',
          detail: '首 Token 时延 P95。'
        }
      ],
      footer: [
        { label: 'Queue P95', metric: 'vllm_queue_p95', unit: 's' },
        { label: 'Prefill P95', metric: 'vllm_prefill_p95', unit: 's' }
      ]
    }),
    card('vllm_kv_cache_usage', {
      icon: 'memory',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [
        {
          label: 'KV 缓存',
          detail: 'KV cache 最高占用。'
        }
      ],
      footer: [{ label: '排队请求', metric: 'vllm_requests_waiting', unit: 'counts' }]
    }),
    card('vllm_tpot_p95', {
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '逐 Token 时延 P95。',
      footer: [
        { label: 'E2E P95', metric: 'vllm_e2e_p95', unit: 's' },
        { label: 'Decode P95', metric: 'vllm_decode_p95', unit: 's' }
      ]
    }),
    card('vllm_qps', {
      icon: 'node',
      compare: true,
      compareFavorableDirection: 'up',
      guide: '成功完成请求速率。',
      footer: [
        { label: '输入 TPM', metric: 'vllm_input_tpm', unit: 'tpm' },
        { label: '输出 TPM', metric: 'vllm_output_tpm', unit: 'tpm' }
      ]
    })
  ],
  charts: [
    chart({
      title: '请求队列趋势',
      subtitle: '运行中 / 排队',
      guide: [
        {
          label: '队列趋势',
          detail: '运行中与排队请求趋势。'
        }
      ],
      series: [
        series('vllm_requests_running', '运行中'),
        series('vllm_requests_waiting', '排队')
      ]
    }),
    {
      title: '时延拆解',
      subtitle: 'Queue / Prefill / Decode / TTFT P95',
      metric: 'vllm_ttft_p95',
      guide: [
        {
          label: '时延拆解',
          detail: '排队、Prefill、Decode 与 TTFT 的 P95。'
        }
      ],
      series: [
        series('vllm_queue_p95', 'Queue P95'),
        series('vllm_prefill_p95', 'Prefill P95'),
        series('vllm_decode_p95', 'Decode P95'),
        series('vllm_ttft_p95', 'TTFT P95')
      ]
    },
    chart({
      title: 'KV 缓存占用',
      subtitle: '最高占用',
      guide: [
        {
          label: 'KV 缓存',
          detail: '按实例取最高 KV 占用。'
        }
      ],
      series: [
        series('vllm_kv_cache_usage', 'KV max')
      ]
    }),
    chart({
      title: 'ITL / E2E',
      subtitle: 'TPOT 与端到端 P95 / P99',
      guide: '逐 Token 与端到端时延。',
      series: [
        series('vllm_tpot_p95', 'ITL P95'),
        series('vllm_itl_p99', 'ITL P99'),
        series('vllm_e2e_p95', 'E2E P95'),
        series('vllm_e2e_p99', 'E2E P99')
      ]
    }),
    {
      title: '输入 / 输出 TPM',
      subtitle: 'tpm',
      metric: 'vllm_output_tpm',
      guide: [
        {
          label: 'TPM',
          detail: '输入与输出 tokens per minute。'
        }
      ],
      series: [
        series('vllm_input_tpm'),
        series('vllm_output_tpm')
      ]
    },
    {
      title: '输入 Token 长度',
      subtitle: 'P50 / P90 / P99 / 均值',
      metric: 'vllm_prompt_tokens_p99',
      guide: [
        {
          label: '输入长度',
          detail: '请求 prompt token 数分布。'
        }
      ],
      series: [
        series('vllm_prompt_tokens_p50', 'P50'),
        series('vllm_prompt_tokens_p90', 'P90'),
        series('vllm_prompt_tokens_p99', 'P99'),
        series('vllm_prompt_tokens_avg', '均值')
      ]
    },
    {
      title: '输出 Token 长度',
      subtitle: 'P50 / P90 / P99 / 均值',
      metric: 'vllm_generation_tokens_p99',
      guide: [
        {
          label: '输出长度',
          detail: '请求生成 token 数分布。'
        }
      ],
      series: [
        series('vllm_generation_tokens_p50', 'P50'),
        series('vllm_generation_tokens_p90', 'P90'),
        series('vllm_generation_tokens_p99', 'P99'),
        series('vllm_generation_tokens_avg', '均值')
      ]
    }
  ],
  statusPanels: [],
  details: [],
  ringPanels: [
    {
      title: '请求队列分布',
      subtitle: '运行中 / 排队',
      centerMetric: 'vllm_requests_running',
      centerCaption: '运行中',
      centerUnit: 'counts',
      // 空闲实例 gauge 常为 0；全 0 占比无业务含义，与时延等面板统一为空态。
      emptyWhenAllZero: true,
      guide: [
        {
          label: '队列分布',
          detail: '运行中与排队请求占比。'
        }
      ],
      segments: [
        {
          label: '运行中',
          metric: 'vllm_requests_running',
          color: '#2f6bff',
          unit: 'counts'
        },
        {
          label: '排队',
          metric: 'vllm_requests_waiting',
          color: '#faad14',
          unit: 'counts'
        }
      ]
    }
  ],
  barPanels: []
};
