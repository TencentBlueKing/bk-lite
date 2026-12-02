import { describe, expect, it } from 'vitest';
import en from '@/app/monitor/locales/en.json';
import zh from '@/app/monitor/locales/zh.json';
import {
  COLLECT_DETECT_BATCH_CONCURRENCY,
  COLLECT_DETECT_POLL_MARGIN_SECONDS,
  classifyCollectDetectCreateError,
  collectDetectAlertType,
  collectDetectMaxRetries,
  defaultCollectDetectTimeoutSeconds,
  getCollectDetectOutputBlocks,
  getCollectDetectResultPresentation,
  HTTP_COLLECT_DETECT_TIMEOUT_SECONDS,
  isEmptyCollectDetectMetrics,
  runWithLimitedConcurrency,
  summarizeCollectDetectError,
} from '../automaticCollectDetect';

describe('collect detect presentation', () => {
  it('maps empty metrics to the orange warning label even when status is success', () => {
    const task = {
      status: 'success' as const,
      error_message: '探测命令已执行，但未采集到有效指标。',
      result: { warning_code: 'empty_metrics', has_metrics: false, exit_code: 0 },
    };
    expect(isEmptyCollectDetectMetrics(task)).toBe(true);
    expect(getCollectDetectResultPresentation(task)).toEqual({
      tone: 'warning',
      titleKey: 'monitor.integrations.collectDetectEmptyMetrics',
    });
    expect(collectDetectAlertType('warning')).toBe('warning');
    expect(collectDetectAlertType('error')).toBe('error');
  });

  it('treats node capacity 429 and the busy message as an orange throttle, not a failure', () => {
    const busy = '同一采集节点同时进行的探测已达上限（2 个），请等待当前探测完成后再试，避免打满节点和 Stargazer。';
    expect(classifyCollectDetectCreateError(429, 'Request was throttled.')).toEqual({
      kind: 'rate_limit',
      preserveMessage: false,
    });
    expect(classifyCollectDetectCreateError(400, busy)).toEqual({
      kind: 'rate_limit',
      preserveMessage: true,
    });
    expect(
      getCollectDetectResultPresentation({
        status: 'warning',
        warning_type: 'rate_limit',
        error_message: busy,
      }).tone
    ).toBe('warning');
    expect(classifyCollectDetectCreateError(500, 'boom').kind).toBe('failed');
  });

  it('keeps probe success green and client warnings distinct', () => {
    expect(
      getCollectDetectResultPresentation({
        status: 'success',
        result: { has_metrics: true },
      }).titleKey
    ).toBe('monitor.integrations.collectDetectSuccess');
    expect(
      getCollectDetectResultPresentation({ status: 'warning' }).titleKey
    ).toBe('monitor.integrations.trialRunWarning');
    expect(
      getCollectDetectResultPresentation({ status: 'failed' }).tone
    ).toBe('error');
  });

  it('shows stdout and stderr separately and does not swallow the chinese error into stderr', () => {
    const blocks = getCollectDetectOutputBlocks({
      result: { stdout: 'cpu value=1', stderr: '' },
    });
    expect(blocks).toEqual([{ label: 'stdout', value: 'cpu value=1' }]);
    expect(
      getCollectDetectOutputBlocks({
        result: { stdout: '', stderr: 'dial tcp: connection refused' },
      })
    ).toEqual([{ label: 'stderr', value: 'dial tcp: connection refused' }]);
  });

  it('truncates the status tooltip to one line', () => {
    expect(summarizeCollectDetectError('  第一行\n第二行  ')).toBe('第一行 第二行');
    expect(summarizeCollectDetectError('x'.repeat(90)).endsWith('…')).toBe(true);
    expect(summarizeCollectDetectError('')).toBe('');
  });
});

describe('collect detect timeout and batch queue', () => {
  it('uses 120 seconds for http and cloud-style plugins and keeps other plugins at 60', () => {
    expect(defaultCollectDetectTimeoutSeconds('http')).toBe(HTTP_COLLECT_DETECT_TIMEOUT_SECONDS);
    expect(defaultCollectDetectTimeoutSeconds(' HTTP ')).toBe(120);
    expect(defaultCollectDetectTimeoutSeconds('cpu')).toBe(60);
    expect(defaultCollectDetectTimeoutSeconds('redfish')).toBe(60);
    const retries = collectDetectMaxRetries(120);
    expect(retries * 2).toBeGreaterThan(120 + COLLECT_DETECT_POLL_MARGIN_SECONDS);
  });

  it('starts batch detects one at a time with a gap so three rows do not hit 2/second', async () => {
    const order: number[] = [];
    let inflight = 0;
    let maxInflight = 0;
    let sleeps = 0;
    await runWithLimitedConcurrency(
      [1, 2, 3],
      async (item) => {
        inflight += 1;
        maxInflight = Math.max(maxInflight, inflight);
        order.push(item);
        inflight -= 1;
      },
      {
        concurrency: COLLECT_DETECT_BATCH_CONCURRENCY,
        gapMs: 600,
        sleep: async () => {
          sleeps += 1;
        },
      }
    );
    expect(order).toEqual([1, 2, 3]);
    expect(maxInflight).toBe(1);
    expect(sleeps).toBe(2);
  });
});

describe('collect detect locales', () => {
  it('adds the empty-metrics label in chinese and english', () => {
    expect(zh.monitor.integrations.collectDetectEmptyMetrics).toBe('未采到指标');
    expect(en.monitor.integrations.collectDetectEmptyMetrics).toBe('No Metrics Collected');
  });
});
