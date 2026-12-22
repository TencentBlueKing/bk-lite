import { describe, expect, it } from 'vitest';
import {
  isReservedScriptMetricId,
  isReservedScriptTagKey,
  parseScriptMetrics,
  readScriptTrial
} from '../scriptMetricsParser';

describe('脚本调试结果', () => {
  it('合并三种格式的同名采样，保留首个值和各自标签，自监控指标不进入业务列表', () => {
    const output = parseScriptMetrics({
      stdout: [
        'load,site=a value=1.1',
        'load{site="b"} 2',
        'load=3',
        'up 0',
        'duration_seconds=1.23',
        'exit_code=1'
      ].join('\n')
    });
    expect(output.selfMetrics).toEqual({ up: 0, duration_ms: 1230, exit_code: 1 });
    expect(output.businessMetrics).toEqual([{
      key: 'load',
      name: 'load',
      value: 1.1,
      tags: { site: 'a' },
      reservedTagKeys: [],
      samples: [
        { value: 1.1, tags: { site: 'a' } },
        { value: 2, tags: { site: 'b' } },
        { value: 3, tags: undefined }
      ]
    }]);
  });

  it('校验保留名时去空格并兼容大写，允许普通指标', () => {
    for (const reserved of [isReservedScriptTagKey, isReservedScriptMetricId]) {
      expect(reserved(' CONFIG_ID ')).toBe(true);
      expect(reserved('BKLITE_SCRIPT_key')).toBe(true);
      expect(reserved('load')).toBe(false);
    }
  });

  it('运行或停止等待不判失败，完成时还要看警告、退出码和错误输出', () => {
    const result = { exit_code: 0, stdout: 'load=1', stderr: 'timeout' };
    for (const status of ['pending', 'running', 'stopped'] as const) {
      expect(readScriptTrial({ status, result }).blocksMetricActions).toBe(false);
    }
    const success = { status: 'success', result: { exit_code: 0 } } as const;
    expect(readScriptTrial(success).blocksMetricActions).toBe(false);
    expect(readScriptTrial({ ...success, result })).toMatchObject({
      blocksMetricActions: true,
      parsedOutput: { isTimeout: true, hasMetrics: true }
    });
    expect(readScriptTrial({ ...success, warning_type: 'no_permission' }).blocksMetricActions).toBe(true);
    expect(readScriptTrial({ ...success, result: { exit_code: 1 } }).blocksMetricActions).toBe(true);
    expect(readScriptTrial({ ...success, error_message: 'agent offline' }).blocksMetricActions).toBe(true);
  });
});
