import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  SCRIPT_MIN_INTERVAL_SECONDS,
  SCRIPT_MISSING_INTERVAL_SECONDS,
  scriptTimeoutFromInterval,
} from '../scriptCollectTimeout';

describe('脚本采集超时', () => {
  it('最小间隔是 10，缺失间隔仍按 60 秒回落后再减 1', () => {
    expect(SCRIPT_MIN_INTERVAL_SECONDS).toBe(10);
    expect(SCRIPT_MISSING_INTERVAL_SECONDS).toBe(60);
    expect(scriptTimeoutFromInterval(undefined)).toBe(59);
    expect(scriptTimeoutFromInterval(null)).toBe(59);
    expect(scriptTimeoutFromInterval(10)).toBe(9);
  });

  it('表单最小值用 10，没有默认值时初始值仍回落 60', () => {
    const source = readFileSync(
      resolve(
        process.cwd(),
        'src/app/monitor/(pages)/integration/list/detail/configure/scriptCollectForm.tsx'
      ),
      'utf8'
    );
    expect(source).toContain('intervalField?.default_value ?? SCRIPT_MISSING_INTERVAL_SECONDS');
    expect(source).toContain('min={SCRIPT_MIN_INTERVAL_SECONDS}');
  });
});
